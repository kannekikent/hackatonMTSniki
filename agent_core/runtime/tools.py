"""Function schemas and structural validation. Execution belongs to ToolPort."""

import json
import math
from pathlib import PurePosixPath

from contracts.types import ToolCall
from .budget import AgentError


_PARAMETERS = {
    "search_docs": {"query": {"type": "string"}},
    "list_files": {"path": {"type": "string"}},
    "read_file": {"path": {"type": "string"}},
    "write_file": {"path": {"type": "string"}, "content": {"type": "string"}},
    "run_command": {"argv": {"type": "array", "items": {"type": "string"}},
                    "cwd": {"type": "string"}, "timeout_s": {"type": "number"}},
}
FUNCTIONS = [
    {"name": name, "description": f"Invoke the trusted {name} tool.",
     "parameters": {"type": "object", "properties": parameters,
                    "required": list(parameters)}}
    for name, parameters in _PARAMETERS.items()
]


def safe_path(path: str, *, allow_root=False) -> str:
    if (not isinstance(path, str) or not path or len(path) > 512
            or "\\" in path or ":" in path or "\0" in path):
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
    if not isinstance(args, dict) or args.keys() != _PARAMETERS[call.name].keys():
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
        args["timeout_s"] = min(timeout, remaining)
    else:
        path = safe_path(args["path"], allow_root=call.name == "list_files")
        args["path"] = path
        if call.name == "write_file":
            if not isinstance(args["content"], str):
                raise AgentError("invalid_tool_arguments")
            if not writable(path, allowed_paths):
                raise AgentError("write_outside_allowed_paths")
            if any(part.lower() == "tests" or part.lower().startswith("test_")
                   for part in PurePosixPath(path).parts):
                raise AgentError("protected_tool_path")
    return ToolCall(call.name, args)
