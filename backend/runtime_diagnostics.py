"""Public diagnostic fields accepted from the trusted Agent Core event stream."""

import re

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

# Mirror SAFE_CODES/STAGES from agent_core/runtime/recovery.py at 7b57ef9.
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
    "public_artifact_consistency_failed", "patch_context_mismatch", "repeated_failed_patch",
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


# The rejected request can exceed A's configured model context limit.
MAX_CONTEXT_DIAGNOSTIC_BYTES = 16 * 1024 * 1024
CONTEXT_ROLES = ("system", "user", "assistant", "function", "functions")
COMPACTION_CATEGORIES = ("old_history", "requirements", "sources", "diagnostic")
PATCH_ERRORS = frozenset({"patch_context_mismatch", "repeated_failed_patch"})
PATCH_REASONS = frozenset({"zero_matches", "multiple_matches", "stale_source_revision", "incompatible_format"})
TRANSPORT_CATEGORIES = frozenset({"connect", "read", "protocol", "other"})
SOURCE_SHA256 = re.compile(r"[a-f0-9]{64}")


def bounded_int(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def runtime_status_fields(data):
    safe = {}
    context_bytes = data.get("context_bytes")
    if bounded_int(context_bytes, MAX_CONTEXT_DIAGNOSTIC_BYTES):
        safe["context_bytes"] = context_bytes
        if data.get("history_reset") is True:
            keys, categories = COMPACTION_CATEGORIES, data.get("categories")
            safe["history_reset"] = True
        else:
            keys, categories = CONTEXT_ROLES, data.get("context_categories")
        if isinstance(categories, dict):
            counts = {key: categories[key] for key in keys
                      if bounded_int(categories.get(key), MAX_CONTEXT_DIAGNOSTIC_BYTES)}
            if counts:
                safe["context_categories"] = counts
    transport = data.get("transport_category")
    if isinstance(transport, str) and transport in TRANSPORT_CATEGORIES:
        safe["transport_category"] = transport
    return safe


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
    if code in PATCH_ERRORS:
        reason = data.get("reason")
        if isinstance(reason, str) and reason in PATCH_REASONS:
            safe["reason"] = reason
        count = data.get("match_count")
        if bounded_int(count, 1000):
            safe["match_count"] = count
        digest = data.get("current_source_sha256")
        if isinstance(digest, str) and SOURCE_SHA256.fullmatch(digest):
            safe["current_source_sha256"] = digest
    return safe
