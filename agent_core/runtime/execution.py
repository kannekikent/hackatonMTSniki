"""Deterministic public verification through ToolPort; no host executor."""
import json

from contracts.types import ToolCall
from .recovery import safe_code


class ExecutionController:
    def __init__(self, workflow):
        self.workflow = workflow
        self.repair_required = False
        self.failed_source = None
        self.baseline = None
        self.baseline_sources = {}
        self.failed_sources = {}
        self.last_changed_path = None

    def source(self, path=None):
        item = self.workflow.reads.files.get(path or self.workflow.source_paths[0])
        return bytes(item.raw) if item and item.complete else None

    def remember_baseline(self):
        if self.baseline is None:
            self.baseline = self.source()
            self.baseline_sources = {p: self.source(p) for p in self.workflow.source_paths}

    def next_call(self):
        w = self.workflow
        if not w.changed or self.repair_required:
            return None
        for kind, argv in w.commands:
            if kind not in w.executed:
                command = w.command_argv(argv) if hasattr(w, "command_argv") else ["python", "-B", *argv]
                return ToolCall("run_command", {"argv": command, "cwd": ".", "timeout_s": 120})
        for path in w.artifacts_required:
            if path not in w.artifacts:
                item = w.reads.files.get(path)
                return ToolCall("read_file", {"path": path, "offset": item.next_offset if item and not item.complete else 0,
                                             "limit": 1024 if w.reads.dataset(path) or path in w.reads.bounded_artifacts else 7000})
        return None

    def failure(self, call, result):
        self.repair_required = True
        self.failed_source = self.source()
        self.failed_sources = {p: self.source(p) for p in self.workflow.source_paths}
        data = result.data
        path = data.get("path") if data.get("path") in self.workflow.source_paths else (self.last_changed_path or self.workflow.source_paths[0])
        line = data.get("line")
        code = safe_code(data.get("error", result.text.split(":", 1)[0]))
        if code == "artifacts_unavailable" and call.args.get("path") == "reports/report.md":
            code = "public_artifact_consistency_failed"
        diagnostic = {"error": code,
                      "path": path, "repair": "Edit the implementation. Runtime will rerun public verification after a changed source write."}
        if type(data.get("exit_code")) is int:
            diagnostic["exit_code"] = data["exit_code"]
        if data.get("exception_type") in {"SyntaxError", "IndentationError", "TabError", "KeyError", "TypeError", "ValueError", "AssertionError", "ImportError", "ModuleNotFoundError", "NameError", "FileNotFoundError"}:
            diagnostic["exception_type"] = data["exception_type"]
        if type(line) is int and 0 < line <= 100000:
            diagnostic["line"] = line
            source = call.args.get("content") if call.name == "write_file" else (self.source(path) or b"").decode("utf-8")
            diagnostic["source_context"] = "\n".join(f"{i+1}: {s}" for i, s in enumerate(source.splitlines())
                                                       if line - 3 <= i < line + 2)[:2000]
        current = self.source(path)
        if current is not None:
            diagnostic["current_source"] = current.decode("utf-8")
        if data.get("reason") in ("empty", "too_large", "missing_public_functions"):
            diagnostic["source_rejection_reason"] = data["reason"]
        if isinstance(data.get("missing_functions"), list):
            diagnostic["missing_functions"] = [x for x in data["missing_functions"]
                                              if isinstance(x, str) and len(x) <= 128][:16]
        public = data.get("public_diagnostic")
        if (isinstance(public, dict) and public.get("visibility") == "public"
                and public.get("test_path") in self.workflow.required
                and public["test_path"].startswith("tests/")
                and self.workflow.reads.complete(public["test_path"])):
            test_source = bytes(self.workflow.reads.files[public["test_path"]].raw).decode("utf-8")
            name = public.get("test_name")
            if isinstance(name, str) and 1 <= len(name) <= 128 and name in test_source:
                diagnostic["public_test"] = {"path": public["test_path"], "name": name}
                for key in ("expected", "actual"):
                    value = public.get(key)
                    if type(value) in (str, int, float, bool) and len(str(value)) <= 512:
                        diagnostic[key] = value
        if code == "public_artifact_consistency_failed":
            mismatch = data.get("public_mismatch")
            if isinstance(mismatch, dict):
                diagnostic["public_mismatch"] = {k: v for k, v in mismatch.items()
                    if k in ("path", "field", "expected", "actual") and type(v) in (str, int, float, bool)
                    and len(str(v)) <= 512 and (k != "path" or v in self.workflow.artifacts_required)}
        public_test = next((self.workflow.reads.files[p] for p in self.workflow.required if p.startswith("tests/") and self.workflow.reads.complete(p)), None)
        if public_test and public_test.complete:
            diagnostic["public_test_context"] = bytes(public_test.raw).decode("utf-8")[:3000]
        readme = self.workflow.reads.files.get("README.md")
        if readme and readme.complete:
            diagnostic["public_requirements"] = bytes(readme.raw).decode("utf-8")[:3000]
        return json.dumps(diagnostic, ensure_ascii=False)
