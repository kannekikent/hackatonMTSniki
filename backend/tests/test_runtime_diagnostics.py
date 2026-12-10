from unittest import TestCase

from controller import runtime_error
from runtime_diagnostics import AGENT_ERRORS, MAX_CONTEXT_DIAGNOSTIC_BYTES, runtime_fields, runtime_status_fields


class RuntimeDiagnosticsTests(TestCase):
    def test_preserve_all_fixed_codes_from_the_agreed_release(self):
        self.assertEqual(len(AGENT_ERRORS), 85)
        self.assertTrue({"unknown_tool", "invalid_tool_path", "protected_tool_path",
                         "empty_model_response", "runtime_error", "tool_not_available",
                         "discovery_step_required"} <= AGENT_ERRORS)
        for code in AGENT_ERRORS:
            with self.subTest(code=code):
                self.assertEqual(runtime_error(code), code)
                self.assertEqual(runtime_fields({"code": code}, max_model_attempts=30), {"code": code})
        self.assertEqual(runtime_error("provider_error: arbitrary body"), "agent_failed")

    def test_safe_fields_are_independent_of_payload_noise(self):
        info = {"code": "invalid_tool_path", "stage": "tool_validation", "phase": "discovery",
                "recoverable": False, "correction_attempt": 0, "correction_limit": 2,
                "model_attempts": 30, "tool_name": None, "exception_type": "ValueError"}
        self.assertEqual(runtime_fields(info | {"content": "synthetic data"}, max_model_attempts=30), info)

    def test_drop_malformed_fields_and_out_of_budget_counts(self):
        base = {"code": "runtime_error"}
        noise = {"stage": "private path", "phase": [], "recoverable": 1, "tool_name": "arbitrary",
                 "exception_type": "raw exception message", "correction_limit": False,
                 "correction_attempt": -1, "model_attempts": 31}
        self.assertEqual(runtime_fields(base | noise, max_model_attempts=30), base)
        self.assertEqual(runtime_fields(base | {"correction_limit": 1, "correction_attempt": 2},
                                        max_model_attempts=30), base | {"correction_limit": 1})
        for payload in (None, [], {"code": ["unknown_tool"]}, {"code": "unknown_tool: path"}):
            with self.subTest(payload=payload):
                self.assertEqual(runtime_fields(payload, max_model_attempts=30), {})


    def test_explicit_repair_budget_accepts_five_but_never_six(self):
        repair = {"code": "patch_context_mismatch", "correction_limit": 5, "correction_attempt": 5}
        self.assertEqual(runtime_fields(repair, max_model_attempts=30), {"code": repair["code"]})
        self.assertEqual(runtime_fields(repair, max_model_attempts=30, max_repairs=5), repair)
        self.assertEqual(runtime_fields(repair | {"correction_attempt": 6}, max_model_attempts=30, max_repairs=10),
                         {"code": repair["code"], "correction_limit": 5})


    def test_context_and_transport_status_only_allow_bounded_metrics_and_enums(self):
        for category in ("connect", "read", "protocol", "other"):
            self.assertEqual(runtime_status_fields({"transport_category": category, "body": "private"}),
                             {"transport_category": category})
        self.assertEqual(runtime_status_fields({
            "context_bytes": 70000, "context_categories": {
                "user": 68000, "assistant": True, "functions": 256, "private": 50, "system": -1,
            }, "transport_category": "private", "source": "private",
        }), {"context_bytes": 70000, "context_categories": {"user": 68000, "functions": 256}})
        self.assertEqual(runtime_status_fields({
            "context_bytes": 64000, "history_reset": True, "categories": {
                "old_history": 71000, "requirements": 1234, "sources": 1000, "diagnostic": 97,
                "function": 100, "private": {"nested": "secret"},
            },
        }), {"context_bytes": 64000, "history_reset": True, "context_categories": {
            "old_history": 71000, "requirements": 1234, "sources": 1000, "diagnostic": 97,
        }})
        for size in (True, -1, MAX_CONTEXT_DIAGNOSTIC_BYTES + 1):
            self.assertEqual(runtime_status_fields({
                "context_bytes": size, "context_categories": {"user": 3}, "transport_category": [],
            }), {})

    def test_patch_metadata_only_attaches_to_fixed_patch_codes(self):
        for reason in ("zero_matches", "multiple_matches", "stale_source_revision", "incompatible_format"):
            patch = {"reason": reason, "match_count": 0, "current_source_sha256": "a" * 64}
            for code in ("patch_context_mismatch", "repeated_failed_patch"):
                with self.subTest(reason=reason, code=code):
                    info = {"code": code, **patch}
                    self.assertEqual(runtime_fields(info | {"current_source": "private", "old": "patch"},
                                                    max_model_attempts=30), info)
            self.assertEqual(runtime_fields({"code": "runtime_error", **patch}, max_model_attempts=30),
                             {"code": "runtime_error"})
        for value in (True, -1, 1001, "0"):
            self.assertEqual(runtime_fields({
                "code": "patch_context_mismatch", "reason": "arbitrary",
                "match_count": value, "current_source_sha256": "A" * 64,
            }, max_model_attempts=30), {"code": "patch_context_mismatch"})
