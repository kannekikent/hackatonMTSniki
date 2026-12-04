"""Trusted materialization and candidate-local ToolPort for ads-analytics."""

import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile, mkdtemp
import unicodedata

from psycopg.types.json import Jsonb

from benchmark.grader import TASK_ID
from benchmark.safe_io import read_bytes, snapshot
from contracts.types import ToolCall, ToolResult
from data_platform.fixture import FIXTURE
from data_platform.materialize import materialize
from file_read import MAX_CHUNK, protected_path, read_chunk
from sandbox import DockerSandbox, SandboxError, capture, noop
from tool_feedback import ToolRejected, command_result, rejection, sandbox_rejection


ROOT = Path(__file__).resolve().parents[1]
PROJECT_ID = "ads-analytics"
REPORTS = ("reports/metrics.json", "reports/report.md")
ANALYZE = ["src/analyze.py", "--input", "data/smoke.json", "--output-dir", "reports"]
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


def register(db, root: Path, dataset: Path = FIXTURE):
    area = Path(mkdtemp(prefix="baseline-", dir=root))
    try:
        repo, evaluation = area / "repo", area / "evaluation"
        meta = materialize(repo, evaluation, dataset=dataset, allow_fixture_evidence=False)
        if (meta["project_id"] != PROJECT_ID
                or git(repo, "rev-parse", "HEAD").decode().strip() != meta["base_commit"]
                or snapshot(repo)["sha256"] != meta["baseline_sha256"]
                or meta["expected_artifacts"] != ["reports/report.md", "reports/metrics.json"]):
            raise ValueError("unverified_baseline")
        definition = json.loads((ROOT / "benchmark/tasks/dev.json").read_text(encoding="utf-8"))
        task = next(item["task"] for item in definition["tasks"] if item["eval_id"] == TASK_ID)
        if task["allowed_paths"] != meta["allowed_paths"]:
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
        """, (PROJECT_ID, "Аналитика рекламных событий", task["description"], str(repo),
              meta["base_commit"], str(evaluation), meta["allowed_paths"], task["acceptance"] + [
                  "Report sections: Method, Results, Limitations, Reproduction. Run the analyzer after editing.",
                  "Use python -I -B src/analyze.py --input data/smoke.json --output-dir reports.",
              ],
              TASK_ID, Jsonb(meta)))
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
    if (git(repo, "rev-parse", "HEAD", guard=guard).decode().strip() != row["base_commit_sha"]
            or snapshot(repo)["sha256"] != meta["baseline_sha256"]):
        raise ValueError("baseline_changed")
    area = state / ("run-" + str(run_id))
    area.mkdir(mode=0o700)
    try:
        checkout, candidate = area / "commit", area / "candidate"
        git(area, "clone", "--no-hardlinks", "--no-checkout", "--", str(repo), "commit", guard=guard)
        git(checkout, "checkout", "--detach", row["base_commit_sha"], guard=guard)
        shutil.copytree(checkout, candidate, ignore=shutil.ignore_patterns(".git"))
        (candidate / "reports").mkdir(exist_ok=True, mode=0o755)
        candidate.chmod(0o755)
        if snapshot(candidate)["sha256"] != meta["baseline_sha256"]:
            raise ValueError("checkout_changed")
        return area, checkout, candidate, evaluation
    except Exception:
        shutil.rmtree(area)
        raise


def command_plan(argv, cwd):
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
    if args in (ANALYZE, ["src/analyze.py"]):
        return ("python", "-I", "-B", *ANALYZE[:-1], "/outputs/tool"), "tool"
    if args in (PUBLIC_TESTS, PUBLIC_TESTS[:-1]):
        return ("python", "-B", *PUBLIC_TESTS), None
    raise ToolRejected("unsupported_command")


class WorkspaceTools:
    def __init__(self, path: Path, roots: tuple[str, ...], sandbox: DockerSandbox, guard=noop):
        self.path = path
        self.roots = roots
        self.sandbox = sandbox
        self.guard = guard

    def cancelled(self):
        self.guard()
        return False

    def write(self, name, content):
        name = relative(name)
        if not allowed(name, self.roots) or len(content) > MAX_FILE:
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
        if name == "search_docs" and args.keys() == {"query"}:
            query = args["query"]
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 512:
                raise ToolRejected("invalid_arguments")
            allowed_docs = ("README.md", "schemas/advertising.json")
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
            argv, case = command_plan(args["argv"], args["cwd"])
            result = self.sandbox.execute(self.path, argv, case=case, deadline=min(45, timeout),
                                          guard=self.guard)
            for path, content in result.files.items():
                self.write("reports/" + path, content)
            return command_result(result)
        known = ("search_docs", "list_files", "read_file", "write_file", "run_command")
        raise ToolRejected("invalid_arguments" if name in known else "unknown_tool")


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
