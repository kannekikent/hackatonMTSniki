"""Function schemas and structural validation. Execution belongs to ToolPort."""

import json
import math
import unicodedata
from pathlib import PurePosixPath

from contracts.types import ToolCall
from .budget import AgentError


_PARAMETERS = {
    "search_docs": {"query": {"type": "string"}},
    "list_files": {"path": {"type": "string"}},
    "read_file": {"path": {"type": "string"},
                  "offset": {"type": "integer", "minimum": 0, "description": "UTF-8 byte offset; use next_offset."},
                  "limit": {"type": "integer", "minimum": 1, "maximum": 7000}},
    "write_file": {"path": {"type": "string"}, "content": {"type": "string"}},
    "run_command": {"argv": {"type": "array", "items": {"type": "string"}},
                    "cwd": {"type": "string", "enum": ["."]}, "timeout_s": {"type": "number"}},
}
FUNCTIONS = [
    {"name": name, "description": f"Invoke the trusted {name} tool.",
     "parameters": {"type": "object", "properties": parameters,
                    "required": ["path"] if name == "read_file" else list(parameters)}}
    for name, parameters in _PARAMETERS.items()
]
FUNCTIONS[-1]["description"] = (
    'Run only public project commands with cwd=".": python -I -B src/analyze.py '
    '--input data/smoke.json --output-dir reports; or python -B -m unittest discover -s tests -v.')
FUNCTIONS.append({"name": "replace_source",
    "description": "Replace one exact unique span in a fully inspected public Python source. Runtime validates the complete result and writes through ToolPort.",
    "parameters": {"type": "object", "properties": {
        "path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"},
        "source_sha256": {"type": "string"}},
        "required": ["path", "old", "new"]}})


def safe_path(path: str, *, allow_root=False) -> str:
    if (not isinstance(path, str) or not path or len(path) > 512
            or "\\" in path or ":" in path
            or any(unicodedata.category(c) == "Cc" for c in path)):
        raise AgentError("invalid_tool_path")
    value = PurePosixPath(path)
    if value.is_absolute() or ".." in value.parts or (str(value) == "." and not allow_root):
        raise AgentError("invalid_tool_path")
    if any(part.lower() in (".git", "hidden_tests", "private_eval", "grader", "grader.py", "secrets")
           or part.lower().startswith(".env") for part in value.parts):
        raise AgentError("protected_tool_path")
    return str(value)


def writable(path: str, allowed_paths: tuple[str, ...]) -> bool:
    for root in allowed_paths:
        normalized = safe_path(root)
        if path == normalized or (root.endswith("/") and path.startswith(normalized + "/")):
            return True
    return False


def validate_call(call: ToolCall, allowed_paths: tuple[str, ...], remaining: float) -> ToolCall:
    if call.name not in _PARAMETERS:
        raise AgentError("unknown_tool")
    args = call.args
    if (not isinstance(args, dict) or
            (call.name == "read_file" and ("path" not in args or not args.keys() <= _PARAMETERS[call.name].keys())) or
            (call.name != "read_file" and args.keys() != _PARAMETERS[call.name].keys())):
        raise AgentError("invalid_tool_arguments")
    try:
        size = len(json.dumps(args, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (ValueError, TypeError, RecursionError):
        raise AgentError("invalid_tool_arguments") from None
    if size > 32768:
        raise AgentError("tool_arguments_limit_exceeded")
    args = dict(args)
    if call.name == "search_docs":
        if not isinstance(args["query"], str) or not 1 <= len(args["query"].strip()) <= 4096:
            raise AgentError("invalid_tool_arguments")
    elif call.name == "run_command":
        argv = args["argv"]
        timeout = args["timeout_s"]
        if (not isinstance(argv, list) or not 1 <= len(argv) <= 64
                or any(not isinstance(arg, str) or not arg or "\0" in arg or len(arg) > 2048
                       for arg in argv)
                or type(timeout) not in (int, float) or not math.isfinite(timeout)
                or timeout <= 0):
            raise AgentError("invalid_tool_arguments")
        args["cwd"] = safe_path(args["cwd"], allow_root=True)
        if args["cwd"] != ".":
            raise AgentError("root_cwd_required")
        args["timeout_s"] = min(timeout, remaining)
    else:
        path = safe_path(args["path"], allow_root=call.name == "list_files")
        args["path"] = path
        if call.name == "read_file":
            if ("offset" in args and (type(args["offset"]) is not int or not 0 <= args["offset"] <= 128 * 1024 * 1024)
                    or "limit" in args and (type(args["limit"]) is not int or not 1 <= args["limit"] <= 7000)):
                raise AgentError("invalid_tool_arguments")
        if call.name == "write_file":
            if not isinstance(args["content"], str):
                raise AgentError("invalid_tool_arguments")
            if not writable(path, allowed_paths):
                raise AgentError("write_outside_allowed_paths")
            if any(part.lower() == "tests" or part.lower().startswith("test_")
                   for part in PurePosixPath(path).parts):
                raise AgentError("protected_tool_path")
    return ToolCall(call.name, args)
