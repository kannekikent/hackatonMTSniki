"""Private, bounded UNVERIFIED records for the worker operator."""

from collections import deque
import difflib
import json
import logging
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from time import time
from uuid import UUID

from benchmark.safe_io import MAX_DATA, read_bytes
from file_read import MAX_CHUNK
from gate import PUBLIC_HINTS
from ml_driver import PUBLIC_PREDICT, PUBLIC_TRAIN
from project_flow import ANALYTICS, flow_for
from public_command import SOURCE_PATHS
from tool_feedback import HINTS, TOOL_NAMES, command_diagnostic
from workspace import MAX_FILE, PUBLIC_TESTS, REPORTS, allowed, command_plan


DIRECTORY = "failure-diagnostics"
RETENTION_SECONDS = 7 * 24 * 60 * 60
MAX_RECORDS = 32
MAX_RECORD_BYTES = 32 * 1024
MAX_TOOL_CALLS = 48
MAX_RUNTIME_ERRORS = 16
DIFF_READ_BYTES = 16 * 1024
DIFF_LINES = 1000
DIFF_HUNKS = 12
DIFF_FILES = 64
SOURCE_PATH = re.compile(r"src/(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*")
PUBLIC_PATHS = frozenset({
    ".", "data", "reports", "schemas", "src", "tests",
    "README.md", "data/smoke.json", "schemas/advertising.json", "src/analyze.py",
    "tests/test_analysis.py", *REPORTS,
})
RECORD_NAME = re.compile(r"unverified-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.json")
PENDING_NAME = re.compile(r"pending-[a-z0-9_]+\.tmp")
LOG = logging.getLogger(__name__)


def directory(state, *, create=False):
    root = state / DIRECTORY
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("invalid_diagnostics_directory")
    return root


def prune(state, *, now=None, purge=False):
    now = time() if now is None else now
    try:
        root = directory(state)
    except FileNotFoundError:
        return
    retained = []
    for path in root.iterdir():
        record, pending = RECORD_NAME.fullmatch(path.name), PENDING_NAME.fullmatch(path.name)
        if not (record or pending):
            continue
        info = path.lstat()
        if (purge or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_size > MAX_RECORD_BYTES or info.st_mtime <= now - RETENTION_SECONDS):
            if not stat.S_ISDIR(info.st_mode):
                path.unlink()
        elif record:
            retained.append((info.st_mtime_ns, path))
    for _, path in sorted(retained, reverse=True)[MAX_RECORDS:]:
        path.unlink()


def safe_arguments(name, args, flow):
    if not isinstance(args, dict):
        return {}
    safe = {}
    path = args.get("path")
    allowed_paths = PUBLIC_PATHS if flow.project_id == ANALYTICS else {
        ".", "README.md", "data", "data/raw", "src", "tests", "artifacts", "reports",
        flow.command[0], *flow.artifacts,
    }
    if isinstance(path, str) and (path in allowed_paths or path in SOURCE_PATHS[flow.final["project_id"] if flow.final else flow.project_id]):
        safe["path"] = path
    if name == "read_file":
        for field in ("offset", "limit"):
            value = args.get(field)
            maximum = MAX_CHUNK if field == "limit" else MAX_DATA
            minimum = 1 if field == "limit" else 0
            if type(value) is int and minimum <= value <= maximum:
                safe[field] = value
    if name == "run_command":
        cwd = args.get("cwd")
        # Explicit public literals only, including the reproduced COORD-07 input.
        if cwd in (".", "src"):
            safe["cwd"] = cwd
        timeout = args.get("timeout_s")
        if type(timeout) in (int, float) and 0 < timeout <= 1200:
            safe["timeout_s"] = timeout
        try:
            _, case = command_plan(args.get("argv"), ".", flow.project_id)
        except ValueError:
            pass
        else:
            commands = {"tool": flow.command, "train": PUBLIC_TRAIN, "predict": PUBLIC_PREDICT}
            if case is None:
                safe["argv"] = ["python", "-B", *PUBLIC_TESTS]
            elif flow.final:
                safe["argv"] = flow.final["commands"][int(case == "predict")]
            else:
                safe["argv"] = ["python", "-I", "-B", *commands[case]]
    return safe


def source_bytes(root, path):
    try:
        return read_bytes(root, path, MAX_FILE)
    except FileNotFoundError:
        return None


def changed_source_paths(checkout, candidate, flow):
    """Discover permitted source paths, including additions and deletions."""
    paths = set()
    for root in (checkout, candidate):
        source = root / "src"
        if source.is_symlink():
            continue
        for directory, _, filenames in os.walk(source, followlinks=False):
            for name in filenames:
                path = (Path(directory) / name).relative_to(root).as_posix()
                if allowed(path, flow.roots):
                    paths.add(path)
    return sorted(paths)


def line_diff(checkout, candidate, paths):
    files, omitted = [], 0
    for path in paths:
        safe_path = not path.startswith("src/") or (len(path) <= 128 and SOURCE_PATH.fullmatch(path))
        try:
            before, after = source_bytes(checkout, path), source_bytes(candidate, path)
        except (ValueError, OSError):
            if safe_path and len(files) < DIFF_FILES:
                files.append({"path": path, "omitted": True})
            else:
                omitted += 1
            continue
        if before == after:
            continue
        if not safe_path or len(files) >= DIFF_FILES:
            omitted += 1
            continue
        before, after = before or b"", after or b""
        if max(len(before), len(after)) > DIFF_READ_BYTES:
            files.append({"path": path, "omitted": True})
            continue
        before, after = before.splitlines(keepends=True), after.splitlines(keepends=True)
        if max(len(before), len(after)) > DIFF_LINES:
            files.append({"path": path, "omitted": True})
            continue
        # Only line ranges are retained. Even added comments and string literals
        # can contain secrets, so no baseline or candidate lines are stored.
        hunks = [
            {"op": op, "old_offset": i, "old_count": j - i, "new_offset": k, "new_count": l - k}
            for op, i, j, k, l in difflib.SequenceMatcher(None, before, after).get_opcodes()
            if op != "equal"
        ]
        files.append({"path": path, "hunks": hunks[:DIFF_HUNKS], "truncated": len(hunks) > DIFF_HUNKS})
    diff = {"format": "line-ranges-v1", "files": files}
    if omitted:
        diff["omitted_files"] = omitted
    return diff


def encode(payload):
    return (json.dumps(payload, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


class FailureDiagnostics:
    def __init__(self, project_id=ANALYTICS):
        self.flow = flow_for(project_id)
        self.tools = []
        self.omitted_tools = 0
        self.failed_checks = set()
        self.runtime_errors = deque(maxlen=MAX_RUNTIME_ERRORS)
        self.omitted_runtime_errors = 0
        self.runtime_status = deque(maxlen=MAX_RUNTIME_ERRORS)

    def append(self, entry):
        if len(self.tools) >= MAX_TOOL_CALLS:
            self.omitted_tools += 1
        else:
            self.tools.append(entry)

    def tool(self, request, result):
        name = request.name if request.name in TOOL_NAMES else "unknown_tool"
        entry = {"name": name, "args": safe_arguments(name, request.args, self.flow), "ok": result.ok}
        code = result.data.get("error")
        if not result.ok:
            entry["error"] = code if isinstance(code, str) and code in HINTS else "tool_unavailable"
        exit_code = result.data.get("exit_code")
        if type(exit_code) is int and -255 <= exit_code <= 255:
            entry["exit_code"] = exit_code
        entry.update(command_diagnostic(request, result))
        if request.name == "read_file" and result.ok:
            entry["incomplete"] = result.data.get("truncated") is True
        self.append(entry)

    def runtime(self, event):
        # The controller passes the same allowlisted metadata written to PostgreSQL.
        if len(self.runtime_errors) == MAX_RUNTIME_ERRORS:
            self.omitted_runtime_errors += 1
        self.runtime_errors.append(event)

    def status(self, event):
        # The controller passes normalized context and transport counters only.
        self.runtime_status.append(event)

    def gate(self, receipt):
        self.failed_checks.update(check.name for check in receipt.checks
                                  if not check.passed and check.name in PUBLIC_HINTS)

    def save(self, state, task_id, run_id, error, *, checkout=None, candidate=None):
        task_id, run_id = str(UUID(str(task_id))), str(UUID(str(run_id)))
        root = directory(state, create=True)
        payload = {
            "status": "UNVERIFIED", "task_id": task_id, "run_id": run_id, "error": error,
            "tools": self.tools, "omitted_tools": self.omitted_tools,
            "negative_checks": sorted(self.failed_checks),
        }
        if self.runtime_errors:
            payload["runtime"] = list(self.runtime_errors)
            payload["omitted_runtime_errors"] = self.omitted_runtime_errors
        if self.runtime_status:
            payload["runtime_status"] = list(self.runtime_status)
        if checkout is not None and candidate is not None:
            paths = changed_source_paths(checkout, candidate, self.flow)
            payload["unverified_diff"] = line_diff(checkout, candidate, (*paths, *self.flow.artifacts))
        raw = encode(payload)
        if len(raw) > MAX_RECORD_BYTES:
            # Preserve file coverage while reducing detail for unusually large records.
            for entry in payload.get("unverified_diff", {}).get("files", []):
                if entry.pop("hunks", None) is not None:
                    entry.pop("truncated", None)
                    entry["omitted"] = True
            raw = encode(payload)
            while len(raw) > MAX_RECORD_BYTES and payload["tools"]:
                payload["tools"] = payload["tools"][1:]
                payload["omitted_tools"] += 1
                raw = encode(payload)
        if len(raw) > MAX_RECORD_BYTES:
            raise ValueError("diagnostics_size")
        with NamedTemporaryFile(dir=root, prefix="pending-", suffix=".tmp", delete=False) as pending:
            staging = Path(pending.name)
            try:
                pending.write(raw)
                pending.close()
                staging.replace(root / f"unverified-{run_id}.json")
            finally:
                staging.unlink(missing_ok=True)
        prune(state)


def maintain(state):
    try:
        prune(state)
    except (OSError, ValueError):
        LOG.warning("Could not prune private failure diagnostics.")
