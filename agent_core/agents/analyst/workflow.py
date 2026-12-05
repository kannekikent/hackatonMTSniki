"""Runtime-enforced public project stages, never an implementation of the solution."""
import ast
import hashlib
import json
import sys

from contracts.types import ToolResult
from agent_core.runtime.budget import AgentError


REQUIRED = ("README.md", "schemas/advertising.json", "src/analyze.py", "tests/test_analysis.py")
ANALYZE = ["src/analyze.py", "--input", "data/smoke.json", "--output-dir", "reports"]
PUBLIC_TESTS = ["-m", "unittest", "discover", "-s", "tests", "-v"]
ARTIFACTS = ("reports/metrics.json", "reports/report.md")
PLAN_FUNCTION = "submit_implementation_plan"
PLAN_SCHEMA = {"name": PLAN_FUNCTION,
               "description": "Submit a concrete plan based on completed public research; this does not execute tools or code.",
               "parameters": {"type": "object", "properties": {
                   "steps": {"type": "array", "items": {"type": "string"}}}, "required": ["steps"]}}


def command_kind(argv):
    if not isinstance(argv, list) or not argv or argv[0] not in ("python", "python3"):
        return None
    args = argv[1:]
    while args and args[0] in ("-I", "-B"):
        args = args[1:]
    if args in (ANALYZE, ["src/analyze.py"]):
        return "analyze"
    if args in (PUBLIC_TESTS, PUBLIC_TESTS[:-1]):
        return "tests"
    return None


class AnalystWorkflow:
    def __init__(self, reads):
        self.reads = reads
        self.planned = False
        self.changed = False
        self.executed = set()
        self.artifacts = set()
        self.revision = 0
        self.failures = {}
        self.blocked_finals = 0

    def missing_reads(self):
        return [path for path in REQUIRED if not self.reads.complete(path)]

    def discovered(self):
        return not self.missing_reads() and "data/smoke.json" in self.reads.sampled

    def needs_plan(self):
        return self.discovered() and not self.planned

    def next_read(self):
        """Only public prerequisites, never a solution or private expected data."""
        for path in self.missing_reads():
            entry = self.reads.files.get(path)
            return {"path": path, "offset": entry.next_offset if entry else 0, "limit": 7000}
        if "data/smoke.json" not in self.reads.sampled:
            return {"path": "data/smoke.json", "offset": 0, "limit": 1024}
        return None

    def feedback(self):
        return {"missing_full_reads": self.missing_reads(),
                "next_read": self.next_read(),
                "input_structure_sample_required": "data/smoke.json" not in self.reads.sampled,
                "input_prefix_min_bytes": 512, "input_sample_budget_bytes": 8192,
                "implementation_plan_required": not self.planned,
                "source_edit_required": not self.changed,
                "successful_commands_required": sorted({"analyze", "tests"} - self.executed),
                "artifact_reads_required": sorted(set(ARTIFACTS) - self.artifacts),
                "cwd": ".", "note": "Read pages using next_offset. Dataset reads are bounded samples, not full input."}

    def _key(self, call):
        args = {k: v for k, v in call.args.items() if k != "timeout_s"}
        raw = json.dumps({"name": call.name, "args": args}, sort_keys=True, ensure_ascii=False)
        # Invalid cwd never becomes valid after an edit. A real command may be retried after repair.
        revision = 0 if call.args.get("cwd") != "." else self.revision
        return revision, hashlib.sha256(raw.encode()).hexdigest()

    def before(self, call):
        if call.name == "read_file" and not self.reads.dataset(call.args["path"]):
            offset = call.args.get("offset", 0)
            entry = self.reads.files.get(call.args["path"])
            if offset and (entry is None or entry.complete or entry.next_offset != offset):
                expected = entry.next_offset if entry and not entry.complete else 0
                return ToolResult(False, f"noncontiguous_file_read: use offset={expected}, the last next_offset, without gaps or overlaps.")
        if call.name == "run_command":
            if self.failures.get(self._key(call), 0):
                raise AgentError("repeated_failed_command")
            if call.args.get("cwd") != ".":
                return ToolResult(False, 'root_cwd_required: keep argv, set cwd="."; paths are relative to project root.')
            kind = command_kind(call.args.get("argv"))
            if kind is None:
                return ToolResult(False, 'unsupported_public_command: use the documented analyzer or unittest argv with cwd=".".')
            self.executed.discard(kind)
            self.artifacts.clear()
        if call.name in ("write_file", "run_command"):
            if not self.discovered() or not self.planned:
                return ToolResult(False, "research_required: " + json.dumps(self.feedback()))
            if self.reads.incomplete:
                return ToolResult(False, "incomplete_file_content: finish contiguous source/document pages before edits or execution.")
        if call.name == "write_file":
            path, text = call.args["path"], call.args["content"]
            if path == "reports/metrics.json":
                return ToolResult(False, "generated_artifact_required: generate metrics by running the analyzer, not by writing invented results.")
            if path.endswith(".py"):
                rejection = self.check_source(path, text)
                if rejection is not None:
                    return rejection
            if path.startswith("src/"):
                # A failed/ambiguous write may still have changed the candidate at the port.
                self.executed.clear()
                self.artifacts.clear()
        return None

    def check_source(self, path, text):
        if not text.strip() or len(text.encode("utf-8")) > 32768:
            return ToolResult(False, "incomplete_python_source: submit one complete bounded Python file.")
        try:
            tree = ast.parse(text, filename="candidate.py")
        except (SyntaxError, ValueError, RecursionError) as error:
            line = error.lineno if isinstance(error, SyntaxError) and type(error.lineno) is int else 0
            return ToolResult(False, f"invalid_python_syntax: line {line}; fix syntax and submit the complete file, not Markdown.")
        definitions = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if path == "src/analyze.py" and not {"analyze", "main"} <= definitions:
            return ToolResult(False, "incomplete_python_source: preserve analyze(data), main() and the existing CLI; a quoted code string is not a program.")
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            for module in modules:
                local = module.replace(".", "/") + ".py"
                if (module.split(".")[0] not in sys.stdlib_module_names
                        and not self.reads.complete(local) and not self.reads.complete("src/" + local)):
                    return ToolResult(False, "unverified_import: use Python 3.11 standard library or fully inspected existing modules; do not invent project packages.")
        return None

    def observe(self, call, result):
        if not result.ok:
            if call.name == "run_command":
                key = self._key(call)
                self.failures[key] = self.failures.get(key, 0) + 1
            return
        if call.name == "write_file":
            path = call.args["path"]
            if path.startswith("src/"):
                self.changed = self.changed or path == "src/analyze.py"
                self.revision += 1
                self.executed.clear()
                self.artifacts.clear()
                self.reads.written(path, call.args["content"])
            elif path in ARTIFACTS:
                self.artifacts.discard(path)
        if call.name == "run_command":
            if type(result.data.get("exit_code")) is int and result.data["exit_code"] == 0:
                self.executed.add(command_kind(call.args["argv"]))
        if (call.name == "read_file" and call.args["path"] in ARTIFACTS
                and self.executed == {"analyze", "tests"} and self.reads.complete(call.args["path"])
                and result.text.strip()):
            self.artifacts.add(call.args["path"])

    def ready(self):
        return (self.discovered() and self.planned and self.changed and not self.reads.incomplete
                and self.executed == {"analyze", "tests"} and self.artifacts == set(ARTIFACTS))

    def gate_failed(self):
        self.executed.clear()
        self.artifacts.clear()
