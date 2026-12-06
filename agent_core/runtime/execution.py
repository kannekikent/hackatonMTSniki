"""Deterministic public verification through ToolPort; no host executor."""
import json

from contracts.types import ToolCall


class ExecutionController:
    def __init__(self, workflow):
        self.workflow = workflow
        self.repair_required = False
        self.failed_source = None
        self.baseline = None
        self.baseline_sources = {}
        self.failed_sources = {}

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
                return ToolCall("run_command", {"argv": ["python", "-B", *argv], "cwd": ".", "timeout_s": 120})
        for path in w.artifacts_required:
            if path not in w.artifacts:
                item = w.reads.files.get(path)
                return ToolCall("read_file", {"path": path, "offset": item.next_offset if item and not item.complete else 0,
                                             "limit": 1024 if w.reads.dataset(path) else 7000})
        return None

    def failure(self, call, result):
        self.repair_required = True
        self.failed_source = self.source()
        self.failed_sources = {p: self.source(p) for p in self.workflow.source_paths}
        data = result.data
        path = data.get("path") if data.get("path") in self.workflow.source_paths else self.workflow.source_paths[0]
        line = data.get("line")
        diagnostic = {"error": data.get("error", result.text.split(":", 1)[0]),
                      "path": path, "repair": "Edit the implementation. Runtime will rerun public verification after a changed source write."}
        if data.get("exception_type") in {"SyntaxError", "IndentationError", "TabError", "KeyError", "TypeError", "ValueError", "AssertionError", "ImportError", "NameError", "FileNotFoundError"}:
            diagnostic["exception_type"] = data["exception_type"]
        if type(line) is int and 0 < line <= 100000:
            diagnostic["line"] = line
            source = call.args.get("content") if call.name == "write_file" else (self.source(path) or b"").decode("utf-8")
            diagnostic["source_context"] = "\n".join(f"{i+1}: {s}" for i, s in enumerate(source.splitlines())
                                                       if line - 3 <= i < line + 2)[:2000]
        public_test = next((self.workflow.reads.files[p] for p in self.workflow.required if p.startswith("tests/") and self.workflow.reads.complete(p)), None)
        if public_test and public_test.complete:
            diagnostic["public_test_context"] = bytes(public_test.raw).decode("utf-8")[:3000]
        return json.dumps(diagnostic, ensure_ascii=False)
