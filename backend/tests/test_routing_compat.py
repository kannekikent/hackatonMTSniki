from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch

from contracts.types import EventKind
from controller import ROUTING_ERRORS, agent_event, runtime_error


class RoutingCompatibilityTests(TestCase):
    def record(self, kind, data, message="discard this free text"):
        queue, job = Mock(), Mock()
        queue.db.transaction.return_value = nullcontext()
        with patch("controller.append_event") as append:
            agent_event(queue, job, {"kind": kind, "message": message, "data": data})
        queue._lock_active.assert_called_once_with(job)
        queue.db.execute.assert_not_called()
        args = append.call_args.args
        self.assertEqual(args[:4], (queue.db, job.run_id, kind.value,
                                    kind.value.replace("_", " ").capitalize() + "."))
        return args[-1]

    def test_status_preserves_allowlisted_decision_without_assigning_role(self):
        routing = {"selected_role": "engineer", "supported": True, "supported_type": "boolean",
                   "reason_category": "within_scope", "allowed_capabilities": ["campaign_metrics"],
                   "refusal_category": "routing_role_project_mismatch",
                   "classification_attempt": 2, "classification_limit": 2}
        data = {"routing": routing | {"reason": "arbitrary", "steps": ["arbitrary"], "limit_reached": True},
                "task": "do not persist"}
        self.assertEqual(self.record(EventKind.STATUS, data), {"routing": routing})

    def test_null_values_and_only_known_capabilities_are_preserved(self):
        routing = {"selected_role": None, "supported": None, "supported_type": "missing",
                   "reason_category": "invalid", "refusal_category": None,
                   "allowed_capabilities": ["etl_ingestion", "unknown", {"key": "value"},
                                             "etl_ingestion", "deduplication"]}
        self.assertEqual(self.record(EventKind.STATUS, {"routing": routing}), {
            "routing": routing | {"allowed_capabilities": ["etl_ingestion", "deduplication"]},
        })

    def test_bad_types_open_ended_codes_and_non_routing_status_are_discarded(self):
        invalid = {"selected_role": ["analyst"], "supported": 1, "supported_type": True,
                   "reason_category": None, "refusal_category": "routing_unrecognized",
                   "allowed_capabilities": "campaign_metrics",
                   "classification_attempt": True, "classification_limit": 2.0}
        for data in ({"routing": invalid}, {"routing": []}, {"status": "running"}):
            with self.subTest(data=data):
                self.assertEqual(self.record(EventKind.STATUS, data), {})

    def test_limit_event_and_following_terminal_code_have_separate_evidence(self):
        limit = {"classification_attempt": 2, "classification_limit": 2,
                 "refusal_category": "routing_role_project_mismatch", "limit_reached": True}
        self.assertEqual(self.record(EventKind.ERROR, {
            "routing": limit | {"selected_role": "engineer", "allowed_capabilities": ["campaign_metrics"]},
        }, "Routing classification limit reached"), {"routing": limit})
        self.assertEqual(self.record(EventKind.ERROR, {}, "routing_project_incompatible"),
                         {"error": "routing_project_incompatible"})
        for not_bool in ("true", 1, False, None):
            with self.subTest(not_bool=not_bool):
                self.assertEqual(self.record(EventKind.ERROR, {"routing": limit | {"limit_reached": not_bool}}),
                                 {"error": "agent_failed"})
        self.assertEqual(self.record(EventKind.ERROR, {"name": "read_file", "code": "research_required"}),
                         {"name": "read_file", "error": "research_required"})

    def test_fixed_routing_errors_remain_literal_and_unknown_codes_are_replaced(self):
        self.assertEqual(len(ROUTING_ERRORS), 13)
        self.assertIn("routing_invalid_function", ROUTING_ERRORS)
        for code in ROUTING_ERRORS:
            with self.subTest(code=code):
                self.assertEqual(runtime_error(code), code)
        self.assertEqual(runtime_error("routing_secret_or_raw_response"), "agent_failed")

    def test_http_status_is_a_bounded_integer_and_body_is_omitted(self):
        common = {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None,
                  "error": "api_error"}
        for status in (100, 429, 599, None, 99, 600, 429.0, "429", True):
            with self.subTest(status=status):
                expected = common | ({"http_status": status} if type(status) is int and 100 <= status <= 599 else {})
                self.assertEqual(self.record(EventKind.MODEL_USAGE, {
                    "error": "api_error", "http_status": status, "body": "do not persist", "model": "discard",
                }), expected)
