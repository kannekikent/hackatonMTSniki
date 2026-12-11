"""Trusted materialization and candidate-local ToolPort."""

import json
import os
from pathlib import Path
import re
import shutil
from secrets import randbelow
from tempfile import NamedTemporaryFile, mkdtemp
import unicodedata

from psycopg.types.json import Jsonb

from benchmark.safe_io import read_bytes, read_json, snapshot
from contracts.types import ToolCall, ToolResult
from data_platform.fixture import FIXTURE
from file_read import MAX_CHUNK, protected_path, read_chunk
from final_tasks import matches_path
from ml_driver import MODEL, PUBLIC_PREDICT, PUBLIC_TRAIN, model_digest, public_phase
from project_flow import ANALYTICS as PROJECT_ID, ANALYZE, ETL, FLOWS, ML, REPORTS, etl_command, flow_for
from sandbox import ML_ARGV, DockerSandbox, SandboxError, capture, noop
from tool_feedback import TOOL_NAMES, ToolRejected, command_result, rejection, sandbox_rejection


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_TESTS = ["-m", "unittest", "discover", "-s", "tests", "-v"]
MAX_FILE = 1024 * 1024


def git(cwd: Path, *args, guard=noop, limit=256 * 1024):
    env = {key: value for key, value in os.environ.items()
           if key in {"PATH", "HOME", "TMPDIR", "LANG"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    code, output = capture(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
         "-c", "user.name=MTS Trusted Worker", "-c", "user.email=worker@example.invalid", *args],
        cwd=cwd, env=env, guard=guard, limit=limit,
    )
    if code:
        raise ValueError("trusted_git_failed")
    return output


def external_state(path: Path) -> Path:
    original = path.expanduser().absolute()
    root = original.resolve()
    if original != root or root in (ROOT, *ROOT.parents) or ROOT in root.parents:
        raise ValueError("state_must_be_external")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = root.stat()
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("state_must_be_private")
    return root


def register(db, root: Path, dataset: Path | None = None, *, project_id=PROJECT_ID):
    flow = FLOWS[project_id]
    area = Path(mkdtemp(prefix="baseline-", dir=root))
    try:
        repo, evaluation = area / "repo", area / "evaluation"
        options = {"challenge_seed": randbelow(2**32)} if project_id == ML else {}
        source = dataset if project_id == ML else (dataset or FIXTURE)
        meta = flow.materialize(repo, evaluation, dataset=source, allow_fixture_evidence=False, **options)
        if project_id == ML:
            from benchmark.ml_protocol import policy as ml_policy

            ml_policy(evaluation)
            metadata_valid = (meta["task_id"] == flow.task_id and all(
                meta[phase + "_argv"] == list(argv) for phase, argv in ML_ARGV.items()
            ))
        else:
            metadata_valid = meta["sandbox_argv"] == ["python", "-I", "-B", *flow.command]
        policy = read_json(evaluation, "policy.json")
        current = snapshot(repo)
        if (meta["project_id"] != project_id or policy["task_id"] != flow.task_id
                or policy["base_commit"] != meta["base_commit"]
                or policy["allow_fixture_evidence"] is not False
                or policy["baseline"] != current
                or git(repo, "rev-parse", "HEAD").decode().strip() != meta["base_commit"]
                or current["sha256"] != (meta["baseline"]["sha256"] if project_id == ML else meta["baseline_sha256"])
                or set(meta["expected_artifacts"]) != set(flow.artifacts)
                or not metadata_valid):
            raise ValueError("unverified_baseline")
        definition = json.loads((ROOT / "benchmark/tasks/dev.json").read_text(encoding="utf-8"))
        task = next(item["task"] for item in definition["tasks"] if item["eval_id"] == flow.task_id)
        if (task["project_id"] != project_id or tuple(task["allowed_paths"]) != flow.roots
                or tuple(meta["allowed_paths"]) != flow.roots):
            raise ValueError("policy_mismatch")
        db.execute("""
            INSERT INTO mts.registered_projects
                (project_id, title, description, base_repo, base_commit_sha, evaluation_dir,
                 allowed_paths, acceptance, evaluation_task, materialization)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (project_id) DO UPDATE SET
                title=excluded.title, description=excluded.description, base_repo=excluded.base_repo,
                base_commit_sha=excluded.base_commit_sha, evaluation_dir=excluded.evaluation_dir,
                allowed_paths=excluded.allowed_paths, acceptance=excluded.acceptance,
                evaluation_task=excluded.evaluation_task, materialization=excluded.materialization
        """, (project_id, flow.title, task["description"], str(repo),
              meta["base_commit"], str(evaluation), meta["allowed_paths"], task["acceptance"] + [
                  "Report sections: Method, Results, Limitations, Reproduction. Run the public CLI after editing.",
                  *("Use python -I -B " + " ".join(command) + "."
                    for command in ((PUBLIC_TRAIN, PUBLIC_PREDICT) if project_id == ML else (flow.command,))),
              ],
              flow.task_id, Jsonb(meta)))
        return meta["base_commit"]
    except Exception:
        shutil.rmtree(area)
        raise


def relative(raw: str, root_allowed=False) -> str:
    if root_allowed and raw == ".":
        return raw
    if (not isinstance(raw, str) or not raw or len(raw) > 512 or "\\" in raw or ":" in raw
            or any(unicodedata.category(char) == "Cc" for char in raw)):
        raise ValueError("invalid_path")
    parts = raw.split("/")
    if any(part in {"", ".", ".."} or part.startswith(".") for part in parts):
        raise ValueError("invalid_path")
    return raw


def allowed(path: str, roots: tuple[str, ...]) -> bool:
    try:
        parts = relative(path).split("/")
    except ValueError:
        return False
    return (any(path.startswith(root) for root in roots)
            and not protected_path(path)
            and not any(part.lower() == "tests" or part.lower().startswith("test_")
                        for part in parts))


def clone_candidate(row, state: Path, run_id, guard=noop):
    repo = Path(row["base_repo"])
    evaluation = Path(row["evaluation_dir"])
    if (state not in repo.parents or repo.parent != evaluation.parent
            or repo.name != "repo" or evaluation.name != "evaluation"
            or repo.resolve() != repo or evaluation.resolve() != evaluation):
        raise ValueError("untrusted_registration")
    meta = row["materialization"]
    flow = flow_for(row["project_id"])
    if flow.final:
        from final_registry import verify_registration

        verify_registration(row, flow.task_id, state, guard)
    else:
        verify_dev_baseline(row, repo, evaluation, guard)
    baseline_sha = meta["baseline"]["sha256"] if flow.final or flow.project_id == ML else meta["baseline_sha256"]
    return clone_verified(repo, evaluation, state, run_id, row["base_commit_sha"], baseline_sha, guard)


def verify_dev_baseline(row, repo, evaluation, guard):
    meta = row["materialization"]
    policy = read_json(evaluation, "policy.json")
    flow = FLOWS[row["project_id"]]
    baseline_sha = meta["baseline"]["sha256"] if flow.project_id == ML else meta["baseline_sha256"]
    if (meta != read_json(evaluation, "materialization.json")
            or policy["task_id"] != flow.task_id
            or row["evaluation_task"] != flow.task_id or meta["project_id"] != flow.project_id
            or policy["base_commit"] != row["base_commit_sha"]
            or git(repo, "rev-parse", "HEAD", guard=guard).decode().strip() != row["base_commit_sha"]
            or snapshot(repo)["sha256"] != baseline_sha):
        raise ValueError("baseline_changed")


def clone_verified(repo, evaluation, state, run_id, base_commit_sha, baseline_sha, guard):
    area = state / ("run-" + str(run_id))
    area.mkdir(mode=0o700)
    try:
        checkout, candidate = area / "commit", area / "candidate"
        git(area, "clone", "--no-hardlinks", "--no-checkout", "--", str(repo), "commit", guard=guard)
        git(checkout, "checkout", "--detach", base_commit_sha, guard=guard)
        shutil.copytree(checkout, candidate, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        if snapshot(candidate)["sha256"] != baseline_sha:
            raise ValueError("checkout_changed")
        (candidate / "reports").mkdir(exist_ok=True, mode=0o755)
        # Docker's unprivileged user can read only this verified tree, even if
        # the worker was started with a restrictive umask. The run parent stays 0700.
        candidate.chmod(0o755)
        for directory, folders, files in os.walk(candidate):
            for folder in folders:
                (Path(directory) / folder).chmod(0o755)
            for name in files:
                child = Path(directory) / name
                child.chmod(0o644 | (child.stat().st_mode & 0o111))
        if snapshot(candidate)["sha256"] != baseline_sha:
            raise ValueError("checkout_changed")
        return area, checkout, candidate, evaluation
    except Exception:
        shutil.rmtree(area)
        raise


def command_plan(argv, cwd, project_id=PROJECT_ID):
    if not isinstance(cwd, str) or not isinstance(argv, list) or not argv or any(
        not isinstance(value, str) or not value for value in argv
    ):
        raise ToolRejected("invalid_arguments")
    if cwd != ".":
        raise ToolRejected("unsupported_cwd")
    if argv[0] not in {"python", "python3"}:
        raise ToolRejected("unsupported_command")
    args = argv[1:]
    while args and args[0] in {"-I", "-B"}:
        args = args[1:]
    flow = flow_for(project_id)
    command = flow.command
    if flow.final:
        from benchmark.final_execution import argv_for, phases

        for public, phase in zip(flow.final["commands"], phases(flow.task_id), strict=True):
            if args == public[3:]:
                return tuple(argv_for(flow.final, phase)), phase
    elif project_id == ML:
        for phase, public in (("train", PUBLIC_TRAIN), ("predict", PUBLIC_PREDICT)):
            if args == public:
                return ML_ARGV[phase], phase
    elif args in (command, command[:1]):
        if project_id == ETL:
            return etl_command("data/raw"), "tool"
        return ("python", "-I", "-B", *command[:-1], "/outputs/tool"), "tool"
    if args in (PUBLIC_TESTS, PUBLIC_TESTS[:-1]):
        return ("python", "-B", *PUBLIC_TESTS), None
    raise ToolRejected("unsupported_command")


class WorkspaceTools:
    def __init__(self, path: Path, roots: tuple[str, ...], sandbox: DockerSandbox, guard=noop,
                 *, project_id=PROJECT_ID):
        self.path = path
        self.roots = roots
        self.sandbox = sandbox
        self.guard = guard
        self.project_id = project_id
        self.flow = flow_for(project_id)
        self.trained_ml = None

    def cancelled(self):
        self.guard()
        return False

    def write(self, name, content):
        name = relative(name)
        protected = self.flow.final["protected_paths"] if self.flow.final else ()
        if (not allowed(name, self.roots) or any(matches_path(name, root) for root in protected)
                or len(content) > MAX_FILE):
            raise ValueError("protected_or_oversized_file")
        files = snapshot(self.path)["files"]
        if len(files) >= 128 and name not in files:
            raise ValueError("candidate_file_count")
        target = self.path / name
        for parent in reversed(target.parent.relative_to(self.path).parents):
            if parent.parts and (self.path / parent).is_symlink():
                raise ValueError("symbolic_link")
        if target.is_symlink() or target.parent.is_symlink():
            raise ValueError("symbolic_link")
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as pending:
            temporary = Path(pending.name)
            try:
                pending.write(content)
                pending.close()
                temporary.chmod(0o644)
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)

    def call(self, call: ToolCall) -> ToolResult:
        self.guard()
        try:
            return self._call(call.name, call.args)
        except ToolRejected as error:
            details = {"expected_cwd": "."} if str(error) == "unsupported_cwd" else {}
            return rejection(str(error), **details)
        except FileNotFoundError:
            return rejection("file_not_found")
        except SandboxError as error:
            return sandbox_rejection(error)
        except (ValueError, KeyError, TypeError, OSError):
            return rejection("tool_unavailable")

    def _call(self, name, args):
        if not isinstance(args, dict):
            raise ToolRejected("invalid_arguments")
        if self.flow.final and name not in self.flow.final["tools"]:
            raise ToolRejected("unknown_tool")
        if name == "search_docs" and args.keys() == {"query"}:
            query = args["query"]
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 512:
                raise ToolRejected("invalid_arguments")
            allowed_docs = (("README.md", "task.json") if self.flow.final else
                            ("README.md", "schemas/ctr_policy.json" if self.project_id == ML else "schemas/advertising.json"))
            words = re.findall(r"\w+", query.lower())
            matches = []
            for doc in allowed_docs:
                lines = read_bytes(self.path, doc, MAX_FILE).decode("utf-8").splitlines()
                scored = sorted(enumerate(lines, 1), key=lambda line: -sum(
                    word in line[1].casefold() for word in words))
                matches.extend(f"{doc}:{line_no} {line}" for line_no, line in scored[:12] if line.strip())
            return ToolResult(True, "\n".join(matches)[:4096])
        if name == "list_files" and args.keys() == {"path"}:
            path = tool_path(args["path"], root_allowed=True)
            files = sorted(snapshot(self.path)["files"])
            hits = [file for file in files if not protected_path(file)
                    and (path == "." or file == path or file.startswith(path + "/"))]
            return ToolResult(True, "\n".join(hits)[:4096])
        if name == "read_file" and "path" in args and args.keys() <= {"path", "offset", "limit"}:
            return read_chunk(self.path, tool_path(args["path"]), args.get("offset", 0), args.get("limit", MAX_CHUNK))
        if name == "write_file" and args.keys() == {"path", "content"}:
            if not isinstance(args["content"], str):
                raise ToolRejected("invalid_arguments")
            path = tool_path(args["path"])
            if not allowed(path, self.roots):
                raise ToolRejected("path_not_allowed")
            try:
                content = args["content"].encode("utf-8")
            except UnicodeEncodeError:
                raise ToolRejected("invalid_arguments") from None
            if len(content) > MAX_FILE:
                raise ToolRejected("invalid_arguments")
            self.write(path, content)
            return ToolResult(True, "File written.")
        if name == "run_command" and args.keys() == {"argv", "cwd", "timeout_s"}:
            timeout = args["timeout_s"]
            if type(timeout) not in {int, float} or not 0 < timeout <= 1200:
                raise ToolRejected("invalid_arguments")
            argv, case = command_plan(args["argv"], args["cwd"], self.project_id)
            if self.flow.final and case is not None:
                from final_runner import public_phase as final_public_phase

                result = final_public_phase(self, self.flow.final, case, timeout)
            elif self.project_id == ML and case in {"train", "predict"}:
                if case == "train":
                    self.trained_ml = None
                result, revision = public_phase(self.path, self.sandbox, case, self.guard, timeout, self.trained_ml)
                if result.exit_code == 0 and case == "train":
                    digest = model_digest(result.files[MODEL])
                    for path, content in result.files.items():
                        self.write(path, content)
                    self.trained_ml = revision, digest
                elif result.exit_code == 0:
                    self.write("artifacts/predictions.csv", result.files["predictions.csv"])
            elif self.project_id == ETL and case == "tool":
                result = self.sandbox.execute_etl(self.path, argv, case=case, deadline=min(45, timeout),
                                                  guard=self.guard)
                for path, content in result.files.items():
                    self.write(path, content)
            else:
                result = self.sandbox.execute(self.path, argv, case=case, deadline=min(45, timeout),
                                              guard=self.guard)
                for path, content in result.files.items():
                    self.write("reports/" + path, content)
            family = self.flow.final["project_id"] if self.flow.final else self.project_id
            stage = case if case in {"train", "predict"} else "unittest" if case is None else (
                "pipeline" if family == ETL else "analyzer"
            )
            return command_result(result, project_id=family, stage=stage, public_tests=not self.flow.final)
        raise ToolRejected("invalid_arguments" if name in TOOL_NAMES else "unknown_tool")


def tool_path(value, *, root_allowed=False):
    if not isinstance(value, str):
        raise ToolRejected("invalid_arguments")
    try:
        path = relative(value, root_allowed=root_allowed)
    except ValueError:
        raise ToolRejected("path_not_allowed") from None
    if path != "." and protected_path(path):
        raise ToolRejected("path_not_allowed")
    return path
