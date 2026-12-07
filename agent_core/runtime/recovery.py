"""Fixed diagnostics and bounded model-correction hints. Never echo raw requests."""

DECODE_ERRORS = frozenset({"empty_model_response", "invalid_model_response", "invalid_tool_arguments"})
TOOL_ERRORS = frozenset({"unknown_tool", "invalid_tool_arguments", "invalid_tool_path", "protected_tool_path",
                         "write_outside_allowed_paths", "tool_arguments_limit_exceeded", "read_only_tool_not_allowed",
                         "tool_not_available", "discovery_step_required"})
SAFE_CODES = DECODE_ERRORS | TOOL_ERRORS | frozenset({
    "runtime_error", "initialization_failed", "invalid_budget", "invalid_repair_budget", "cancelled",
    "cancellation_check_failed", "event_sink_failed", "timeout", "max_calls_exceeded", "role_not_implemented",
    "unsupported_project", "unsupported_task", "ambiguous_task", "invalid_plan", "invalid_implementation_plan",
    "access_denied", "authentication_failed", "api_error", "rate_limited", "provider_error",
    "transport_or_tls_error", "missing_provider_configuration", "invalid_provider_configuration", "invalid_model_request",
    "model_refused_or_truncated", "model_output_limit_exceeded", "context_limit_exceeded",
    "tool_failed", "invalid_tool_result", "tool_result_limit_exceeded", "root_cwd_required",
    "incomplete_file_content", "invalid_read_metadata", "noncontiguous_file_read", "source_read_limit_exceeded",
    "research_required", "unverified_import", "invalid_python_syntax", "incomplete_python_source",
    "baseline_source_reused", "unchanged_failed_source", "report_instead_of_source_repair",
    "public_artifact_consistency_failed", "patch_context_mismatch", "repeated_failed_patch",
    "generated_artifact_required", "unsupported_public_command", "execution_not_verified",
    "command_failed", "unsupported_cwd", "unsupported_command", "invalid_arguments", "artifacts_unavailable",
    "dataset_sample_budget_exceeded", "repeated_failed_command", "analyst_prerequisites_not_met",
    "report_write_failed", "gate_failed", "gate_unavailable", "invalid_gate_receipt", "empty_gate",
    "routing_invalid_json", "routing_invalid_schema", "routing_invalid_supported", "routing_missing_role",
    "routing_invalid_reason_category", "routing_invalid_role", "routing_invalid_steps", "routing_contradiction",
    "routing_role_project_mismatch", "routing_project_incompatible", "routing_out_of_scope", "routing_ambiguous_task",
    "routing_invalid_function",
})
STAGES = frozenset({"initialization", "routing", "discovery_model", "execution_model", "implementation_plan",
                    "model_decode", "tool_validation", "tool_dispatch", "tool_result", "report_write",
                    "gate_check", "finalize"})


def safe_code(value):
    return value if isinstance(value, str) and value in SAFE_CODES else "runtime_error"


def correction_hint(code):
    if code == "baseline_source_reused":
        return "The submitted source is byte-identical to the inspected baseline. Make a concrete implementation change."
    if code == "unchanged_failed_source":
        return "The submitted source is byte-identical to the failed candidate. Inspect the latest source and change the failing implementation."
    if code == "report_instead_of_source_repair":
        return "Repair a permitted source file before editing a report or another artifact."
    if code == "patch_context_mismatch":
        return "The old span must occur exactly once in the latest inspected source. Read the current file and submit a precise replacement."
    if code == "discovery_step_required":
        return "Follow the current next_read prerequisite exactly: read_file path and byte offset. Do not reread another completed file or skip pages."
    if code in {"unknown_tool", "tool_not_available", "read_only_tool_not_allowed"}:
        return "research_required: use only the currently supplied function names. During research use list_files, search_docs, read_file; never classify_task or a made-up tool."
    if code in {"invalid_tool_path", "protected_tool_path", "write_outside_allowed_paths"}:
        return "Use public project-relative POSIX paths from list_files, without traversal, absolute paths or protected files. Do not access secrets or evaluation."
    if code in {"invalid_tool_arguments", "tool_arguments_limit_exceeded"}:
        return 'Follow the function schema exactly: read_file has path and optional integer offset/limit; list_files has path. No extra fields. Commands require cwd=".".'
    if code == "invalid_implementation_plan":
        return 'Call submit_implementation_plan with only steps: an array of 1-20 nonempty concrete strings, each at most 1024 characters. Do not call project tools or execute code.'
    return "Return a nonempty valid assistant response or one valid native call to an available function, with arguments as a JSON object. Do not repeat the malformed response."
