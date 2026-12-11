"""Public ToolPort errors. Never echo exceptions or command output."""

from contracts.types import ToolResult
from public_command import COMMAND_HINTS, command_failure


TOOL_NAMES = ("search_docs", "list_files", "read_file", "write_file", "run_command")

# A03-FIX can reject a request before it reaches ToolPort. Its known public
# codes can be stored, but a pre-dispatch event never supplies trusted args.
AGENT_PREFLIGHT_ERRORS = frozenset({
    "generated_artifact_required", "incomplete_file_content", "incomplete_python_source",
    "invalid_python_syntax", "noncontiguous_file_read", "research_required", "root_cwd_required",
    "unsupported_public_command", "unverified_import",
})


def public_preflight(data):
    name, code = data.get("name"), data.get("code")
    if name in TOOL_NAMES and isinstance(code, str) and code in AGENT_PREFLIGHT_ERRORS:
        return {"name": name, "error": code}
    return {}


HINTS = {
    "invalid_arguments": "Check the required argument names, types and bounds for this tool.",
    "unknown_tool": "Use a tool listed in the function definitions.",
    "unsupported_cwd": 'Use cwd="." and paths relative to the project root.',
    "unsupported_command": "Run the public project CLI or public tests listed in the README.",
    "path_not_allowed": "Use a regular file at a permitted project-relative path.",
    "file_not_found": "Check the path against the public project files.",
    "invalid_read_offset": "Use offset=0 or the next_offset returned by the previous read.",
    "invalid_utf8": "Read a UTF-8 text file and start at a UTF-8 character boundary.",
    "read_limit_splits_character": "Increase limit to at least 4 bytes for the next UTF-8 character.",
    "read_changed": "The file changed during the read. Restart from offset=0.",
    "command_failed": "The command exited unsuccessfully. Check the public CLI and candidate source.",
    "command_timeout": "The sandbox command reached its time limit.",
    "command_output_limit": "The sandbox command produced too much output. Reduce its output and retry.",
    "artifacts_unavailable": "The required public outputs could not be collected. Generate the artifacts listed in the README.",
    "execution_unavailable": "The sandbox could not complete the command.",
    "tool_unavailable": "The tool could not complete this request.",
}


class ToolRejected(ValueError):
    """A rejection with a category from the public allowlist."""


def rejection(code, **data):
    return ToolResult(False, HINTS[code], {"error": code, **data})


def sandbox_rejection(error):
    code = {
        "timeout": "command_timeout",
        "output_limit": "command_output_limit",
        "missing_outputs": "artifacts_unavailable",
        "docker_exec_failed": "artifacts_unavailable",
    }.get(str(error), "execution_unavailable")
    return rejection(code)


def command_result(execution, *, project_id, stage, public_tests=True):
    if execution.exit_code == 0:
        return ToolResult(True, "Command completed.", {"exit_code": 0})

    fields = command_failure(execution.output, project_id=project_id, stage=stage, exit_code=execution.exit_code,
                             public_tests=public_tests)
    return ToolResult(False, COMMAND_HINTS[fields["failure_category"]], {"error": "command_failed", **fields})


def command_diagnostic(request, result):
    """Select the diagnostic produced by WorkspaceTools, never a child event payload."""
    if (request.name != "run_command" or result.ok
            or result.data.get("error") != "command_failed"):
        return {}
    return {key: result.data[key] for key in ("error", "exit_code", "command_stage", "failure_category",
                                               "exception_type", "path", "line", "public_diagnostic")
            if key in result.data}
