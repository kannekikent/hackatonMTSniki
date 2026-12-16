import argparse
from dataclasses import dataclass
from importlib import import_module
import os
import signal
from threading import Event as StopEvent
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from contracts.types import (
    AgentOutcome, EventSink, GatePort, RunContext, Status, Task, ToolPort, can_transition,
)
from database import DatabaseSettings
from final_tasks import final_tasks
from projects import FIXTURE_ID
from runtime_diagnostics import MAX_REPAIRS


WORKER_LOCK = 20917102
CLAIM_LOCK = 20917103


def provider_configured(project_id):
    project_id = final_tasks().get(project_id, {}).get("project_id", project_id)
    provider = os.environ.get("AGENT_PROVIDER", "gigachat")
    if provider == "gemini":
        return all(os.environ.get(name) for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_QUOTA_PATH"))
    if provider == "openrouter":
        model = os.environ.get("OPENROUTER_MODEL", "")
        return bool(os.environ.get("OPENROUTER_API_KEY") and model.endswith(":free"))
    if provider != "gigachat":
        return False
    model = os.environ.get("GIGACHAT_MODEL")
    if project_id == "ads-analytics":
        model = model or os.environ.get("GIGACHAT_MODEL_ANALYST")
    return bool(os.environ.get("GIGACHAT_CREDENTIALS") and model)


class LostLease(Exception):
    pass


@dataclass(frozen=True)
class Job:
    run_id: UUID
    token: UUID
    task: Task
    base_commit_sha: str | None

    def context(self) -> RunContext:
        if self.base_commit_sha is None:
            raise ValueError("A trusted baseline commit is required to run an agent.")
        return RunContext(str(self.run_id), self.task, self.base_commit_sha)


def call_agent(context: RunContext, tools: ToolPort, emit: EventSink, gate: GatePort) -> AgentOutcome:
    """Entry point for the trusted checkout and ports supplied by the next stage."""
    return import_module("agent_core.entrypoint").run_agent(context, tools, emit, gate)


def acquire_worker(db) -> bool:
    return db.execute("SELECT pg_try_advisory_lock(%s) AS locked", (WORKER_LOCK,)).fetchone()["locked"]


def append_event(db, run_id, kind, message, data):
    row = db.execute("""
        UPDATE mts.runs SET next_seq = next_seq + 1 WHERE run_id = %s RETURNING next_seq
    """, (run_id,)).fetchone()
    db.execute("""
        INSERT INTO mts.events (run_id, seq, kind, message, data) VALUES (%s, %s, %s, %s, %s)
    """, (run_id, row["next_seq"], kind, message, Jsonb(data)))


def ensure_transition(previous: Status, target: Status):
    if not can_transition(previous, target):
        raise ValueError(f"Forbidden transition: {previous.value} -> {target.value}")


class Queue:
    """Queue operations use an autocommit connection and explicit transactions."""

    def __init__(self, db, lease_seconds: int = 60):
        if not 1 <= lease_seconds <= 600:
            raise ValueError("Lease must be between 1 and 600 seconds.")
        self.db = db
        self.lease_seconds = lease_seconds

    def claim(self, project_id: str) -> Job | None:
        with self.db.transaction():
            locked = self.db.execute("SELECT pg_try_advisory_xact_lock(%s) AS locked",
                                     (CLAIM_LOCK,)).fetchone()["locked"]
            if not locked or self.db.execute(
                "SELECT 1 FROM mts.runs WHERE finished_at IS NULL",
            ).fetchone():
                return None
            row = self.db.execute("""
                SELECT task_id, title, description, project_id, allowed_paths, acceptance, base_commit_sha
                FROM mts.tasks
                WHERE status = 'queued' AND cancel_requested_at IS NULL AND project_id = %s
                ORDER BY created_at, task_id LIMIT 1 FOR UPDATE SKIP LOCKED
            """, (project_id,)).fetchone()
            if row is None:
                return None

            run_id, token = uuid4(), uuid4()
            self.db.execute("""
                INSERT INTO mts.runs (run_id, task_id, status, base_commit_sha, lease_token, lease_expires_at)
                VALUES (%s, %s, 'routing', %s, %s, clock_timestamp() + make_interval(secs => %s))
            """, (run_id, row["task_id"], row["base_commit_sha"], token, self.lease_seconds))
            self._task_status(row["task_id"], Status.QUEUED, Status.ROUTING)
            append_event(self.db, run_id, "status", "Task claimed.", {"status": "routing"})
            task = Task(str(row["task_id"]), row["title"], row["description"], row["project_id"],
                        tuple(row["allowed_paths"]), tuple(row["acceptance"]))
            return Job(run_id, token, task, row["base_commit_sha"])

    def _task_status(self, task_id, previous: Status, target: Status):
        ensure_transition(previous, target)
        self.db.execute("""
            UPDATE mts.tasks SET status = %s, updated_at = clock_timestamp() WHERE task_id = %s
        """, (target.value, task_id))

    def _lock_active(self, job: Job):
        row = self.db.execute("""
            SELECT t.task_id, t.status, t.cancel_requested_at, r.run_id, r.role, r.base_commit_sha
            FROM mts.tasks t JOIN mts.runs r USING (task_id)
            WHERE r.run_id = %s AND r.lease_token = %s AND r.finished_at IS NULL
              AND r.lease_expires_at > clock_timestamp()
            FOR UPDATE OF t, r
        """, (job.run_id, job.token)).fetchone()
        if row is None:
            raise LostLease("Run lease is unavailable.")
        return row

    def renew(self, job: Job):
        with self.db.transaction():
            row = self._lock_active(job)
            self.db.execute("""
                UPDATE mts.runs SET lease_expires_at = clock_timestamp() + make_interval(secs => %s)
                WHERE run_id = %s
            """, (self.lease_seconds, job.run_id))
            return row["cancel_requested_at"] is not None

    def advance(self, job: Job, target: Status):
        if target not in {Status.RUNNING, Status.VALIDATING}:
            raise ValueError("B02 can only advance an active run.")
        with self.db.transaction():
            row = self._lock_active(job)
            if row["cancel_requested_at"] is not None:
                self._finish(row, Status.CANCELLED, "cancel_requested")
                return False
            self._task_status(row["task_id"], Status(row["status"]), target)
            self.db.execute("UPDATE mts.runs SET status = %s WHERE run_id = %s",
                            (target.value, job.run_id))
            append_event(self.db, job.run_id, "status", "Run status updated.", {"status": target.value})
            return True

    def finish_failure(self, job: Job, code: str):
        with self.db.transaction():
            row = self._lock_active(job)
            if row["cancel_requested_at"] is not None:
                self._finish(row, Status.CANCELLED, "cancel_requested")
                return Status.CANCELLED
            self._finish(row, Status.FAILED, code)
            return Status.FAILED

    def _finish(self, row, target: Status, code: str):
        self._task_status(row["task_id"], Status(row["status"]), target)
        result = {
            "outcome": {"succeeded": False, "role": row["role"]},
            "receipt_id": None, "report_path": None, "metrics": {},
            "commit_sha": None, "base_commit_sha": row["base_commit_sha"],
            "artifact_ids": [], "error": code,
        }
        self.db.execute("""
            UPDATE mts.runs SET status = %s, finished_at = clock_timestamp(), result = %s,
                                lease_token = NULL, lease_expires_at = NULL
            WHERE run_id = %s
        """, (target.value, Jsonb(result), row["run_id"]))
        kind = "error" if target == Status.FAILED else "status"
        append_event(self.db, row["run_id"], kind, "Run closed.", {"status": target.value, "code": code})

    def recover(self):
        with self.db.transaction():
            row = self.db.execute("""
                SELECT t.task_id, t.status, t.cancel_requested_at, r.run_id, r.role, r.base_commit_sha
                FROM mts.tasks t JOIN mts.runs r USING (task_id)
                WHERE r.finished_at IS NULL AND r.lease_expires_at <= clock_timestamp()
                FOR UPDATE OF t, r
            """).fetchone()
            if row:
                if row["cancel_requested_at"] is None:
                    self._finish(row, Status.FAILED, "lease_expired")
                else:
                    self._finish(row, Status.CANCELLED, "cancel_requested")
            # Queued tasks have no run or run-scoped event sequence.
            ensure_transition(Status.QUEUED, Status.CANCELLED)
            self.db.execute("""
                UPDATE mts.tasks SET status = 'cancelled', updated_at = clock_timestamp()
                WHERE status = 'queued' AND cancel_requested_at IS NOT NULL
            """)


def fake_runner(job: Job, queue: Queue):
    queue.renew(job)
    return AgentOutcome(succeeded=False, role=None, error="fake_runner_no_gate")



def tick(queue: Queue, runner=fake_runner, *, project_id: str = FIXTURE_ID):
    queue.recover()
    job = queue.claim(project_id)
    if job is None:
        return False
    try:
        if not queue.advance(job, Status.RUNNING):
            return True
        try:
            runner(job, queue)
        except LostLease:
            raise
        except Exception:
            queue.finish_failure(job, "runner_error")
        else:
            # There is no trusted receipt, candidate commit or finalization in B02.
            queue.finish_failure(job, "fake_runner_no_gate")
    except LostLease:
        # A stopped or expired owner cannot update the run. Recovery closes it.
        pass
    return True


def supported_profile(executable, root, project_id, role):
    # Inspect the trusted A profile without provider credentials or a model call.
    from sandbox import capture

    code, _ = capture([str(executable), "-B", "-c",
        "from agent_core.agents.profiles import project_profile;"
        f"p=project_profile({project_id!r});"
        f"raise SystemExit(0 if p.implemented and p.role.value == {role!r} else 1)"],
        cwd=root, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": str(root)}, timeout=10)
    return code == 0


def supported_engineer(executable, root):
    return supported_profile(executable, root, "ads-etl", "engineer")


def main():
    parser = argparse.ArgumentParser(description="Trusted platform worker")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fake", action="store_true", help="process only the synthetic B02 fixture")
    mode.add_argument("--real", action="store_true", help="run a registered educational project")
    mode.add_argument("--register", action="store_true", help="materialize and register an educational project")
    parser.add_argument("--once", action="store_true", help="run one recovery and claim cycle")
    parser.add_argument("--state-dir", help="private host directory outside the platform checkout")
    parser.add_argument("--dataset", help="trusted dataset for registration")
    parser.add_argument("--project", choices=("ads-analytics", "ads-etl", "ads-ml", *final_tasks()),
                        default="ads-analytics")
    parser.add_argument("--final-runtime-bundle", help="register all C06 definitions from this verified private directory")
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--max-repairs", type=int, choices=range(MAX_REPAIRS + 1),
                        default=RunContext.max_repairs, help="trusted repair budget for the real worker (default: 2)")
    args = parser.parse_args()
    if args.fake and os.environ.get("B02_FIXTURE_MODE") != "1":
        parser.error("--fake requires B02_FIXTURE_MODE=1")
    if args.final_runtime_bundle and (not args.register or args.dataset):
        parser.error("--final-runtime-bundle requires --register without --dataset")
    if args.register and args.project in final_tasks() and not args.final_runtime_bundle:
        parser.error("use --register --final-runtime-bundle to register all C06 definitions")
    if not args.fake and not args.state_dir:
        parser.error("--state-dir is required")
    if not 1 <= args.timeout <= 1200:
        parser.error("--timeout must be between 1 and 1200 seconds")

    stop = StopEvent()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    try:
        with DatabaseSettings.from_env().connect(autocommit=True, row_factory=dict_row) as db:
            if not acquire_worker(db):
                raise SystemExit("Another worker already owns the queue.")
            queue = Queue(db)
            if not args.fake:
                from pathlib import Path

                from workspace import ROOT, external_state, register

                state = external_state(Path(args.state_dir))
                if args.register:
                    if args.final_runtime_bundle:
                        from final_registry import register_all

                        registered = register_all(db, state, Path(args.final_runtime_bundle))
                        print(f"Registered {len(registered)} C06 definitions for controlled verification.")
                        return
                    sha = register(db, state, project_id=args.project, **({"dataset": Path(args.dataset).absolute()}
                                                 if args.dataset else {}))
                    print(f"Registered {args.project} at {sha}.")
                    return
                from controller import real_tick
                from sandbox import DockerSandbox

                executable = Path(os.environ.get("B03_AGENT_PYTHON",
                                                  ROOT / "agent_core/.venv/bin/python")).absolute()
                if not executable.is_file():
                    raise SystemExit("Trusted Agent Core interpreter required.")
                if args.project == "ads-etl" and not supported_engineer(executable, ROOT):
                    raise SystemExit("An implemented A04 Data Engineer profile is required for ads-etl.")
                if args.project == "ads-ml" and not supported_profile(executable, ROOT, args.project, "ml_engineer"):
                    raise SystemExit("An implemented A05 ML Engineer profile is required for ads-ml.")
                family = final_tasks().get(args.project, {}).get("project_id", args.project)
                if family != args.project:
                    from project_flow import FLOWS

                    if not supported_profile(executable, ROOT, family, FLOWS[family].role.value):
                        raise SystemExit("The trusted Agent Core profile for this C06 project is required.")
                if not provider_configured(family):
                    raise SystemExit("Local provider credentials and model configuration required.")
                sandbox = DockerSandbox(state)
                sandbox.reap()
                print(f"Trusted worker active for {args.project}.", flush=True)
            else:
                print("B02 fake worker active for the synthetic fixture.", flush=True)
            while not stop.is_set():
                if args.fake:
                    tick(queue)
                else:
                    real_tick(queue, state, sandbox, stop, executable, args.timeout,
                              project_id=args.project, max_repairs=args.max_repairs)
                if args.once or stop.wait(1):
                    break
    except Exception as error:
        raise SystemExit(f"Worker stopped ({type(error).__name__})") from None


if __name__ == "__main__":
    main()
