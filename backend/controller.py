"""Host-only controller for the real A02/C02 trusted pipeline."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import selectors
import shutil
import subprocess
import time
from uuid import uuid4

from psycopg.types.json import Jsonb

from contracts.types import AgentOutcome, EventKind, Role, RunContext, Status, ToolCall
from failure_diagnostics import FailureDiagnostics, LOG as DIAGNOSTICS_LOG, maintain
from final_tasks import final_tasks
from gate import TrustedGate, prepare_publication
from project_flow import ETL, FLOWS, ML, flow_for
from runtime_diagnostics import AGENT_ERRORS, ROUTING_ERRORS, runtime_fields, runtime_status_fields
from sandbox import SandboxError, kill_process
from tool_feedback import TOOL_NAMES, command_diagnostic, public_preflight
from worker import LostLease, append_event
from workspace import PROJECT_ID, ROOT, WorkspaceTools, clone_candidate


ROUTING_ENUMS = {
    "selected_role": frozenset({"analyst", "engineer", "ml_engineer", None}),
    "supported_type": frozenset({
        "boolean", "string", "integer", "number", "array", "object", "null", "missing", "other",
    }),
    "reason_category": frozenset({"within_scope", "project_mismatch", "out_of_scope", "ambiguous", "invalid"}),
}
ROUTING_CAPABILITIES = frozenset({
    "descriptive_analysis", "campaign_metrics", "data_quality_report", "analysis_code_edit",
    "etl_ingestion", "normalization", "deduplication", "data_pipeline_code_edit",
    "feature_preparation", "model_training", "model_evaluation", "ml_pipeline_code_edit",
})


# Only stable runtime codes are stored. Model-authored text is never persisted as an error.
RUNTIME_ERRORS = AGENT_ERRORS | {"agent_failed"}


def runtime_error(value):
    return value if isinstance(value, str) and value in RUNTIME_ERRORS else "agent_failed"


def routing_fields(data, *, limit_event=False):
    if not isinstance(data, dict) or (limit_event and data.get("limit_reached") is not True):
        return {}

    safe = {}
    refusal = data.get("refusal_category")
    if isinstance(refusal, str) and refusal in ROUTING_ERRORS:
        safe["refusal_category"] = refusal
    for key, allowed in (("classification_attempt", (1, 2)), ("classification_limit", (2,))):
        value = data.get(key)
        if type(value) is int and value in allowed:
            safe[key] = value

    if limit_event:
        safe["limit_reached"] = True
        return safe

    if "refusal_category" in data and refusal is None:
        safe["refusal_category"] = None
    for key, options in ROUTING_ENUMS.items():
        value = data.get(key)
        if key in data and (value is None or isinstance(value, str)) and value in options:
            safe[key] = value
    if "supported" in data and (data["supported"] is None or type(data["supported"]) is bool):
        safe["supported"] = data["supported"]
    capabilities = data.get("allowed_capabilities")
    if isinstance(capabilities, list):
        safe["allowed_capabilities"] = list(dict.fromkeys(
            item for item in capabilities if isinstance(item, str) and item in ROUTING_CAPABILITIES
        ))
    return safe


def usage_fields(data):
    safe = {}
    model = data.get("model")
    if os.environ.get("AGENT_PROVIDER") == "gemini" and model in (
            "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"):
        safe["model"] = model
        tree = os.environ.get("GEMINI_SOFTWARE_TREE", "")
        image = os.environ.get("GEMINI_WORKER_IMAGE", "")
        if re.fullmatch(r"[a-f0-9]{40}", tree) and re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            safe.update(software_tree=tree, worker_image=image)
    if type(data.get("attempt")) is int and 1 <= data["attempt"] <= 1000:
        safe["attempt"] = data["attempt"]
    if type(data.get("ok")) is bool:
        safe["ok"] = data["ok"]
    seconds = data.get("seconds")
    if type(seconds) in (float, int) and 0 <= seconds <= 1200 and math.isfinite(seconds):
        safe["seconds"] = seconds
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = data.get(key)
        safe[key] = value if type(value) is int and 0 <= value <= 10_000_000 else None
    if data.get("error") is not None:
        safe["error"] = runtime_error(data["error"])
    http_status = data.get("http_status")
    if type(http_status) is int and 100 <= http_status <= 599:
        safe["http_status"] = http_status
    return safe


class RunInterrupted(Exception):
    pass


class RunGuard:
    def __init__(self, queue, job, stop, seconds):
        self.queue = queue
        self.job = job
        self.stop = stop
        self.deadline = time.monotonic() + seconds
        self.last = 0

    def __call__(self):
        now = time.monotonic()
        if self.stop.is_set():
            raise RunInterrupted("worker_stopping")
        if now >= self.deadline:
            raise RunInterrupted("run_deadline")
        if now - self.last >= 1:
            if self.queue.renew(self.job):
                raise RunInterrupted("cancel_requested")
            self.last = now


def agent_env():
    return {key: value for key, value in os.environ.items()
            if key.startswith(("GIGACHAT_", "OPENROUTER_", "GEMINI_")) or key in {"AGENT_PROVIDER",
                "AGENT_MAX_CONTEXT_BYTES", "AGENT_MAX_TOOL_RESULT_BYTES", "AGENT_PREFETCH_PUBLIC_RESEARCH", "SSL_CERT_FILE",
                "SSL_CERT_DIR", "PATH", "LANG", "TMPDIR",
            }} | {"PYTHONPATH": f"{ROOT}:{ROOT / 'backend'}", "PYTHONUTF8": "1",
                  "PYTHONDONTWRITEBYTECODE": "1"}


def agent_messages(process, guard):
    line = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            guard()
            if not selector.select(0.1):
                continue
            data = os.read(process.stdout.fileno(), 4096)
            if not data:
                raise ValueError("agent_disconnected")
            line.extend(data)
            while b"\n" in line:
                end = line.index(b"\n")
                if end > 65536:
                    raise ValueError("agent_message_limit")
                yield json.loads(line[:end])
                del line[:end + 1]
            if len(line) > 65536:
                raise ValueError("agent_message_limit")


def send(process, body):
    raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) >= 65536:
        raise ValueError("agent_message_limit")
    process.stdin.write(raw + b"\n")
    process.stdin.flush()


def agent_event(queue, job, message, *, expected_role=Role.ANALYST, max_model_attempts=RunContext.max_calls,
                max_repairs=RunContext.max_repairs):
    kind = EventKind(message["kind"])
    data = message["data"]
    if not isinstance(data, dict):
        raise ValueError("invalid_agent_event")
    with queue.db.transaction():
        queue._lock_active(job)
        safe = {}
        event_message = kind.value.replace("_", " ").capitalize() + "."
        if kind == EventKind.ROUTED:
            role = Role(data["role"])
            if role != expected_role:
                raise RunInterrupted("unsupported_project_role")
            queue.db.execute("UPDATE mts.runs SET role = %s WHERE run_id = %s",
                             (role.value, job.run_id))
            safe["role"] = role.value
        elif kind in {EventKind.TOOL_STARTED, EventKind.TOOL_FINISHED}:
            name = data.get("name")
            if name in TOOL_NAMES:
                safe["name"] = name
            if type(data.get("ok")) is bool:
                safe["ok"] = data["ok"]
        elif kind == EventKind.GATE and type(data.get("passed")) is bool:
            safe["passed"] = data["passed"]
        elif kind == EventKind.MODEL_USAGE:
            safe = usage_fields(data)
        elif kind == EventKind.STATUS:
            routing = routing_fields(data.get("routing"))
            safe = runtime_status_fields(data)
            if routing:
                safe["routing"] = routing
            elif safe.get("history_reset"):
                event_message = "Trusted context compacted."
            elif "context_bytes" in safe:
                event_message = "Model context limit reached."
            elif "transport_category" in safe:
                event_message = "Provider transport error."
        elif kind == EventKind.ERROR:
            diagnostic = runtime_fields(data.get("runtime"), max_model_attempts=max_model_attempts,
                                        max_repairs=max_repairs)
            routing = routing_fields(data.get("routing"), limit_event=True)
            if diagnostic:
                event_message = diagnostic["code"]
                safe = {"error": event_message, "runtime": diagnostic}
            elif routing:
                safe = {"routing": routing}
            else:
                safe = public_preflight(data) or {"error": runtime_error(message.get("message"))}
        append_event(queue.db, job.run_id, kind.value, event_message, safe)
    return safe


def invoke_agent(executable, context, tools, gate, queue, job, guard, *, diagnostics=None) -> AgentOutcome:
    child = subprocess.Popen(
        [str(executable), "-B", "-m", "agent_process"], cwd=ROOT, env=agent_env(),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        send(child, asdict(context))
        for message in agent_messages(child, guard):
            action = message["action"]
            if action == "outcome":
                result = message["result"]
                # The outcome carries only a vetted error code. Usage comes from sanitized events.
                if type(result["succeeded"]) is not bool:
                    raise ValueError("invalid_agent_result")
                return AgentOutcome(result["succeeded"], Role(result["role"]) if result["role"] else None,
                                    result["receipt_id"], result["report_path"],
                                    error=None if result["succeeded"] else runtime_error(result.get("error")))
            if action == "tool":
                request = ToolCall(**message["request"])
                tool_result = tools.call(request)
                if (command := command_diagnostic(request, tool_result)):
                    with queue.db.transaction():
                        queue._lock_active(job)
                        append_event(queue.db, job.run_id, EventKind.ERROR.value, command["error"],
                                     {"name": "run_command", **command})
                if diagnostics is not None:
                    diagnostics.tool(request, tool_result)
                result = asdict(tool_result)
            elif action == "cancelled":
                result = {"cancelled": tools.cancelled()}
            elif action == "emit":
                event_data = agent_event(queue, job, message, expected_role=gate.flow.role,
                                         max_model_attempts=context.max_calls, max_repairs=context.max_repairs)
                if diagnostics is not None:
                    if message["kind"] == EventKind.ERROR:
                        if "runtime" in event_data:
                            diagnostics.runtime(event_data["runtime"])
                        elif "name" in event_data:
                            diagnostics.append({**event_data, "stage": "agent_preflight", "ok": False})
                    elif message["kind"] == EventKind.STATUS:
                        status = {key: value for key, value in event_data.items() if key != "routing"}
                        if status:
                            diagnostics.status(status)
                result = {}
            elif action == "gate":
                if not queue.advance(job, Status.VALIDATING):
                    raise RunInterrupted("cancel_requested")
                receipt = gate.check()
                if diagnostics is not None:
                    diagnostics.gate(receipt)
                guard()
                if not receipt.passed:
                    if not queue.advance(job, Status.RUNNING):
                        raise RunInterrupted("cancel_requested")
                result = asdict(receipt)
            else:
                raise ValueError("unknown_agent_action")
            send(child, result)
    finally:
        if child.poll() is None:
            kill_process(child)
        child.stdin.close()
        child.stdout.close()
    raise ValueError("agent_disconnected")


def verify_project_publication(proof, job, receipt, commit, *, project_id=ETL):
    flow = FLOWS[project_id]
    execution = proof.get("execution") if isinstance(proof, dict) else None
    if (not isinstance(execution, dict)
            or proof.get("task_id") != str(job.task.task_id) or proof.get("run_id") != str(job.run_id)
            or proof.get("receipt_id") != receipt.receipt_id or proof.get("commit_sha") != commit
            or proof.get("candidate_sha256") != receipt.candidate_sha256
            or execution.get("task_id") != flow.task_id
            or execution.get("project_id") != project_id):
        raise ValueError("publication_run_mismatch")


def record_ml_progress(queue, job, phase, state):
    with queue.db.transaction():
        queue._lock_active(job)
        append_event(queue.db, job.run_id, EventKind.STATUS.value, f"ML {phase} {state}.",
                     {"verification": {"phase": phase, "state": state}})


def publish(queue, job, receipt, commit, files, guard):
    guard()
    flow = flow_for(job.task.project_id) if job.task.project_id.startswith("final-") else FLOWS.get(
        job.task.project_id, FLOWS[PROJECT_ID])
    expected_files = flow.publication_names
    if (len(files) != len(expected_files) or {name for name, _, _ in files} != expected_files
            or not all(data for _, _, data in files)):
        raise ValueError("publication_artifacts_required")
    if flow.final:
        proof = json.loads(next(content for name, _, content in files if name == "grader.json"))
        actual = {name: sha256(content).hexdigest() for name, _, content in files if name != "grader.json"}
        if (proof["final_task_id"] != flow.task_id or proof["task_id"] != str(job.task.task_id)
                or proof["run_id"] != str(job.run_id) or proof["base_commit_sha"] != job.base_commit_sha
                or proof["receipt_id"] != receipt.receipt_id or proof["commit_sha"] != commit
                or proof["candidate_sha256"] != receipt.candidate_sha256 or proof["artifact_sha256"] != actual
                or receipt.metrics.get("execution_verified") != 1 or receipt.metrics.get("fixture_mode") != 0):
            raise ValueError("C06 publication binding mismatch")
    elif flow.project_id in {ETL, ML}:
        proof = json.loads(next(content for name, _, content in files if name == "grader.json"))
        verify_project_publication(proof, job, receipt, commit, project_id=flow.project_id)
        if flow.project_id == ML:
            phases = proof["execution"]["cases"]["primary"]["phases"]
            expected = {Path(path).name: digest for phase in phases.values()
                        for path, digest in phase["files"].items()}
            actual = {name: sha256(content).hexdigest() for name, _, content in files
                      if name not in {"grader.json", "changes.diff"}}
            if actual != expected:
                raise ValueError("publication_artifact_mismatch")
    with queue.db.transaction():
        row = queue._lock_active(job)
        if row["cancel_requested_at"] is not None:
            raise RunInterrupted("cancel_requested")
        if row["status"] != Status.VALIDATING or row["role"] != flow.role or not receipt.passed:
            raise ValueError("publication_forbidden")
        artifact_ids = []
        for name, media_type, data in files:
            artifact_id = uuid4()
            queue.db.execute("""
                INSERT INTO mts.artifacts
                    (artifact_id, run_id, name, media_type, size_bytes, sha256, content)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (artifact_id, job.run_id, name, media_type, len(data), sha256(data).hexdigest(), data))
            artifact_ids.append(str(artifact_id))
        queue.db.execute("""
            INSERT INTO mts.comments (comment_id, task_id, kind, body) VALUES (%s, %s, 'tracker', %s)
        """, (uuid4(), row["task_id"], f"{flow.verifier} verification passed. Commit {commit}."))
        queue._task_status(row["task_id"], Status.VALIDATING, Status.READY)
        outcome = {
            "outcome": {"succeeded": True, "role": flow.role.value},
            "receipt_id": receipt.receipt_id, "report_path": "reports/report.md",
            "metrics": receipt.metrics, "commit_sha": commit,
            "base_commit_sha": row["base_commit_sha"], "artifact_ids": artifact_ids, "error": None,
        }
        published = queue.db.execute("""
            UPDATE mts.runs SET status = 'ready_for_review', finished_at = clock_timestamp(),
                candidate_sha256 = %s, result = %s, lease_token = NULL, lease_expires_at = NULL
            WHERE run_id = %s AND lease_token = %s AND lease_expires_at > clock_timestamp()
        """, (receipt.candidate_sha256, Jsonb(outcome), job.run_id, job.token))
        if published.rowcount != 1:
            raise LostLease("Publication lease expired.")
        append_event(queue.db, job.run_id, "status", "Independent verification passed.",
                     {"status": Status.READY.value})
        if time.monotonic() >= guard.deadline or guard.stop.is_set():
            raise RunInterrupted("run_deadline")


def real_tick(queue, state: Path, sandbox, stop, executable: Path, timeout: int, *,
              project_id=PROJECT_ID, max_repairs=RunContext.max_repairs):
    maintain(state)
    queue.recover()
    job = queue.claim(project_id)
    if job is None:
        return False
    area, published = None, False
    checkout = candidate = None
    diagnostics = FailureDiagnostics(project_id)
    guard = RunGuard(queue, job, stop, timeout)
    try:
        if os.environ.get("AGENT_PROVIDER") == "gemini":
            spec = final_tasks().get(job.task.project_id)
            if not spec or (job.task.title, job.task.description) != (spec["title"], spec["description"]):
                raise RunInterrupted("unsupported_task")
        row = queue.db.execute("""
            SELECT * FROM mts.registered_projects WHERE project_id = %s
        """, (job.task.project_id,)).fetchone()
        if (row is None or row["base_commit_sha"] != job.base_commit_sha
                or tuple(row["allowed_paths"]) != job.task.allowed_paths):
            raise RunInterrupted("baseline_unavailable")
        area, checkout, candidate, evaluation = clone_candidate(row, state, job.run_id, guard)
        if not queue.advance(job, Status.RUNNING):
            return True
        tools = WorkspaceTools(candidate, job.task.allowed_paths, sandbox, guard, project_id=project_id)
        context = replace(job.context(), timeout_s=timeout, max_repairs=max_repairs)
        if tools.flow.final:
            from final_gate import FinalGate

            spec = tools.flow.final
            context = replace(context, task=replace(context.task, project_id=spec["project_id"]),
                              max_calls=spec["resources"]["model_calls"],
                              max_repairs=min(max_repairs, spec["resources"]["repairs"]))
            gate = FinalGate(candidate, evaluation, area, project_id, sandbox, guard,
                             run_id=job.run_id, task_id=job.task.task_id,
                             policy_hash=row["materialization"]["policy_sha256"])
        else:
            gate = TrustedGate(candidate, evaluation, area, job.task.allowed_paths, sandbox, guard,
                               project_id=project_id, run_id=job.run_id, task_id=job.task.task_id,
                               progress=lambda phase, stage: record_ml_progress(queue, job, phase, stage))
        outcome = invoke_agent(executable, context, tools, gate, queue, job, guard,
                               diagnostics=diagnostics)
        if not outcome.succeeded:
            raise RunInterrupted(runtime_error(outcome.error))
        receipt, commit, files = prepare_publication(gate, checkout, job.base_commit_sha, outcome, guard)
        publish(queue, job, receipt, commit, files, guard)
        published = True
    except LostLease:
        pass
    except (RunInterrupted, ValueError, OSError, SandboxError, KeyError, TypeError) as error:
        code = str(error) if isinstance(error, RunInterrupted) else "controller_failed"
        try:
            if queue.finish_failure(job, code) == Status.FAILED:
                try:
                    diagnostics.save(state, job.task.task_id, job.run_id, code,
                                     checkout=checkout, candidate=candidate)
                except (OSError, ValueError):
                    DIAGNOSTICS_LOG.warning("Could not save private failure diagnostics.")
        except LostLease:
            pass
    finally:
        if area is not None:
            if published:
                for folder in area.iterdir():
                    if folder.name not in {"commit", "c06-evidence.json"}:
                        shutil.rmtree(folder)
            else:
                shutil.rmtree(area)
    return True
