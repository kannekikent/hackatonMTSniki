"""Public diagnostic fields accepted from the trusted Agent Core event stream."""

from contracts.types import RunContext
from tool_feedback import TOOL_NAMES


MAX_REPAIRS = 5


ROUTING_ERRORS = frozenset({
    "routing_invalid_json", "routing_invalid_schema", "routing_invalid_supported",
    "routing_missing_role", "routing_invalid_reason_category", "routing_invalid_role",
    "routing_invalid_steps", "routing_invalid_function", "routing_contradiction",
    "routing_role_project_mismatch", "routing_project_incompatible", "routing_out_of_scope",
    "routing_ambiguous_task",
})

# Mirror SAFE_CODES/STAGES from agent_core/runtime/recovery.py at c76fbf9.
# Keep the boundary local so a different Agent Core checkout cannot widen it.
AGENT_ERRORS = ROUTING_ERRORS | frozenset({
    "access_denied", "ambiguous_task", "analyst_prerequisites_not_met", "api_error",
    "artifacts_unavailable", "authentication_failed", "cancellation_check_failed", "cancelled",
    "command_failed", "context_limit_exceeded", "dataset_sample_budget_exceeded",
    "discovery_step_required", "empty_gate", "empty_model_response", "event_sink_failed",
    "execution_not_verified", "gate_failed", "gate_unavailable", "generated_artifact_required",
    "incomplete_file_content", "incomplete_python_source", "initialization_failed",
    "invalid_arguments", "invalid_budget", "invalid_gate_receipt", "invalid_implementation_plan",
    "invalid_model_request", "invalid_model_response", "invalid_plan", "invalid_provider_configuration",
    "invalid_python_syntax", "invalid_read_metadata", "invalid_repair_budget", "invalid_tool_arguments",
    "invalid_tool_path", "invalid_tool_result", "max_calls_exceeded", "missing_provider_configuration",
    "model_output_limit_exceeded", "model_refused_or_truncated", "noncontiguous_file_read",
    "protected_tool_path", "provider_error", "rate_limited", "read_only_tool_not_allowed",
    "repeated_failed_command", "report_write_failed", "research_required", "role_not_implemented",
    "root_cwd_required", "runtime_error", "source_read_limit_exceeded", "timeout",
    "tool_arguments_limit_exceeded", "tool_failed", "tool_not_available", "tool_result_limit_exceeded",
    "transport_or_tls_error", "unknown_tool", "unsupported_command", "unsupported_cwd",
    "unsupported_project", "unsupported_public_command", "unsupported_task", "unverified_import",
    "write_outside_allowed_paths",
    "baseline_source_reused", "unchanged_failed_source", "report_instead_of_source_repair",
    "public_artifact_consistency_failed", "patch_context_mismatch",
})

RUNTIME_ENUMS = {
    "stage": frozenset({
        "initialization", "routing", "discovery_model", "execution_model", "implementation_plan",
        "model_decode", "tool_validation", "tool_dispatch", "tool_result", "report_write",
        "gate_check", "finalize",
    }),
    "phase": frozenset({"initialization", "routing", "discovery", "planning", "execution", "finalization"}),
    "exception_type": frozenset({
        "AgentError", "TypeError", "ValueError", "KeyError", "AttributeError", "RecursionError", "other",
    }),
}


def runtime_fields(data, *, max_model_attempts, max_repairs=RunContext.max_repairs):
    if not isinstance(data, dict):
        return {}
    code = data.get("code")
    if not isinstance(code, str) or code not in AGENT_ERRORS:
        return {}

    safe = {"code": code}
    for key, allowed in RUNTIME_ENUMS.items():
        value = data.get(key)
        if isinstance(value, str) and value in allowed:
            safe[key] = value
    if type(data.get("recoverable")) is bool:
        safe["recoverable"] = data["recoverable"]
    repair_cap = min(max_repairs, MAX_REPAIRS)
    for key, maximum in (("correction_limit", repair_cap), ("correction_attempt", repair_cap),
                         ("model_attempts", max_model_attempts)):
        value = data.get(key)
        if type(value) is int and 0 <= value <= maximum:
            safe[key] = value
    if safe.get("correction_attempt", 0) > safe.get("correction_limit", repair_cap):
        del safe["correction_attempt"]
    if "tool_name" in data and data["tool_name"] in (None, *TOOL_NAMES):
        safe["tool_name"] = data["tool_name"]
    return safe
