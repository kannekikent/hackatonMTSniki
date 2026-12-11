"""Offline router regressions; actual provider series is a separate opt-in probe."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from contracts.types import Role
from agent_core.agents.profiles import project_profile, validate_route
from agent_core.agents.routing import classify, ROUTING_FUNCTION, ROUTING_FUNCTIONS
from agent_core.agents.routing_probe import CASES, run_series
from agent_core.provider import ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget
from agent_core.tests.runtime_support import context, response, settings, SECRET, CoreRuntime, Tools, Gate


def decision(role="analyst", supported=True, reason="within_scope", steps=None):
    return {"role": role, "supported": supported, "reason_category": reason,
            "steps": ["Inspect public project and implement requested deliverable"] if steps is None else steps}


def native(value):
    return response(name=ROUTING_FUNCTION, args=value)


class RoutingTests(unittest.TestCase):
    def route(self, replies, *, project="ads-analytics", task=None, max_calls=30, emit=None):
        gateway = ModelGateway(settings(max_retries=0))
        ctx = context()
        ctx = replace(ctx, task=replace(ctx.task, project_id=project, description=task or ctx.task.description))
        budget, events = RunBudget(max_calls, 5), []
        result, error = None, None
        def sink(event):
            events.append(event)
            if emit:
                emit(event)
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            try:
                result = classify(ctx, project_profile(project), lambda messages: gateway.complete(
                    messages, ROUTING_FUNCTIONS, role=None, budget=budget, emit=sink,
                    cancelled=lambda: False, function_name=ROUTING_FUNCTION), sink)
            except AgentError as exc:
                error = str(exc)
        return result, error, events, sdk, budget

    def test_exact_russian_and_paraphrases_reach_same_native_router(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertEqual(cases[0]["task"], "Посчитай показы, уникальные клики в течение 24 часов, CTR и пропуски категории по кампаниям")
        for case in cases[:4]:
            with self.subTest(case=case["id"]):
                result, error, _, sdk, _ = self.route([native(decision())], task=case["task"])
                self.assertIsNone(error)
                self.assertEqual(result.role, Role.ANALYST)
                sent = sdk.call_args.args[0]
                self.assertEqual(json.loads(sent["messages"][1]["content"])["description"], case["task"])
                self.assertEqual(sent["function_call"], {"name": ROUTING_FUNCTION})
                self.assertNotIn("expected", json.loads(sent["messages"][1]["content"]))

    def test_false_within_scope_contradiction_has_one_correction(self):
        result, error, events, sdk, budget = self.route([
            native(decision(supported=False)), native(decision())])
        self.assertIsNone(error)
        self.assertEqual(result.role, Role.ANALYST)
        diagnostics = [e.data["routing"] for e in events if "routing" in e.data]
        self.assertEqual(diagnostics[0]["refusal_category"], "routing_contradiction")
        self.assertEqual(diagnostics[0]["supported_type"], "boolean")
        self.assertIs(diagnostics[0]["supported"], False)
        self.assertEqual(sdk.call_count, budget.attempts)
        self.assertEqual(budget.attempts, 2)

    def test_wrong_role_can_be_corrected_without_forcing_project_role(self):
        result, error, _, sdk, _ = self.route([native(decision("engineer")), native(decision())])
        self.assertIsNone(error)
        self.assertEqual(result.role, Role.ANALYST)
        self.assertEqual(sdk.call_count, 2)

    def test_wrong_role_remaining_after_limit_is_project_refusal(self):
        result, error, events, sdk, _ = self.route([native(decision("engineer")), native(decision("engineer"))])
        self.assertIsNone(result)
        self.assertEqual(error, "routing_project_incompatible")
        self.assertEqual(sdk.call_count, 2)
        self.assertTrue(events[-1].data["routing"]["limit_reached"])
        self.assertEqual(events[-1].data["routing"]["refusal_category"], "routing_role_project_mismatch")
        decisions = [e.data["routing"] for e in events if "selected_role" in e.data.get("routing", {})]
        self.assertTrue(all(d["selected_role"] == "engineer" and d["supported"] for d in decisions))

    def test_clear_project_mismatch_out_of_scope_and_ambiguity_are_terminal(self):
        for role, reason, expected in (("engineer", "project_mismatch", "routing_project_incompatible"),
                                       ("none", "out_of_scope", "routing_out_of_scope"),
                                       ("none", "ambiguous", "routing_ambiguous_task")):
            with self.subTest(reason=reason):
                result, error, _, sdk, budget = self.route([native(decision(role, False, reason, []))])
                self.assertIsNone(result)
                self.assertEqual(error, expected)
                self.assertEqual(sdk.call_count, 1)
                self.assertEqual(budget.attempts, 1)

    def test_supported_must_be_explicit_boolean(self):
        for value in (None, "true", 1, [], {}):
            with self.subTest(value=value):
                bad = decision(supported=value)
                _, error, events, sdk, _ = self.route([native(bad), native(bad)])
                self.assertEqual(error, "routing_invalid_supported")
                self.assertEqual(sdk.call_count, 2)
                diagnostic = next(e.data["routing"] for e in events if "routing" in e.data)
                self.assertIsNone(diagnostic["supported"])
        bad = decision()
        del bad["supported"]
        _, error, _, _, _ = self.route([native(bad), native(bad)])
        self.assertEqual(error, "routing_invalid_supported")

    def test_distinct_invalid_role_and_category_are_not_unsupported_task(self):
        for bad, expected in ((decision("admin"), "routing_invalid_role"),
                              (decision(reason="unknown"), "routing_invalid_reason_category"),
                              (decision(steps=[]), "routing_invalid_steps")):
            with self.subTest(expected=expected):
                _, error, _, _, _ = self.route([native(bad), native(bad)])
                self.assertEqual(error, expected)

    def test_malformed_json_can_be_corrected_once(self):
        result, error, events, sdk, _ = self.route([response("not JSON"), native(decision())])
        self.assertIsNone(error)
        self.assertEqual(result.role, Role.ANALYST)
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(next(e.data["routing"] for e in events if "routing" in e.data)["refusal_category"], "routing_invalid_json")

    def test_model_budget_prevents_an_extra_classification_request(self):
        _, error, _, sdk, budget = self.route([native(decision(supported=False))], max_calls=1)
        self.assertEqual(error, "max_calls_exceeded")
        self.assertEqual(sdk.call_count, 1)
        self.assertEqual(budget.attempts, 1)

    def test_classification_limit_never_requests_third_response(self):
        _, error, events, sdk, budget = self.route([native(decision(supported=False))] * 3)
        self.assertEqual(error, "routing_contradiction")
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(budget.attempts, 2)
        self.assertTrue(events[-1].data["routing"]["limit_reached"])

    def test_diagnostics_are_emitted_before_acceptance_validation(self):
        observed = []
        def validate(profile, plan):
            self.assertTrue(observed)
            self.assertEqual(observed[-1].message, "Routing decision evaluated")
            return validate_route(profile, plan)
        with patch("agent_core.agents.routing.validate_route", side_effect=validate):
            result, error, _, _, _ = self.route([native(decision())], emit=observed.append)
        self.assertIsNone(error)
        self.assertEqual(result.role, Role.ANALYST)

    def test_safe_diagnostics_do_not_replay_raw_reason_or_secrets(self):
        bad = decision()
        bad["private_reason"] = SECRET
        result, error, events, sdk, _ = self.route([native(bad), native(decision())])
        self.assertIsNone(error)
        self.assertNotIn(SECRET, repr(events))
        for event in events:
            data = event.data.get("routing")
            if data and "selected_role" in data:
                self.assertEqual(set(data), {"selected_role", "supported", "supported_type", "reason_category",
                    "allowed_capabilities", "refusal_category", "classification_attempt", "classification_limit"})
        retry = json.dumps(sdk.call_args.args[0]["messages"])
        self.assertNotIn("private_reason", retry)
        self.assertNotIn(SECRET, retry)

    def test_native_routing_does_not_leave_an_orphan_function_in_execution(self):
        gateway = ModelGateway(settings())
        with patch.object(gateway, "_sdk_request", side_effect=[native(decision()), response("Report")]) as sdk:
            outcome = CoreRuntime(gateway).run(context(), Tools(), lambda _: None, Gate())
        self.assertTrue(outcome.succeeded)
        history = sdk.call_args.args[0]["messages"]
        self.assertTrue(any(m.get("role") == "assistant" and m.get("content") for m in history))
        self.assertFalse(any(m.get("function_call", {}).get("name") == ROUTING_FUNCTION for m in history))

    def test_engineer_and_ml_routing_does_not_claim_execution_readiness(self):
        for project, role in (("ads-etl", "engineer"), ("ads-ml", "ml_engineer")):
            with self.subTest(project=project):
                result, error, _, _, _ = self.route([native(decision(role))], project=project)
                self.assertIsNone(error)
                self.assertEqual(result.role.value, role)
                self.assertEqual(project_profile(project).implemented, project == "ads-etl")

    def test_probe_labels_never_enter_model_input_and_all_cases_are_predefined(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        replies = []
        for case in cases:
            expected = case["expected"]
            reason = {None: "within_scope", "routing_project_incompatible": "project_mismatch",
                      "routing_out_of_scope": "out_of_scope", "routing_ambiguous_task": "ambiguous"}[expected["error"]]
            replies.append(native(decision(expected["role"] or "none", expected["error"] is None,
                                           reason, None if expected["error"] is None else [])))
        gateway, logs = ModelGateway(settings()), []
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            summary = run_series(gateway, cases, logs.append)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["passed"], 12)
        self.assertEqual(summary["model_attempts"], 12)
        self.assertFalse(summary["product_e2e"])
        for call in sdk.call_args_list:
            self.assertNotIn("expected", json.loads(call.args[0]["messages"][1]["content"]))

    def test_named_function_validation_rejects_unknown_function_without_api(self):
        gateway = ModelGateway(settings())
        with patch.object(gateway, "_sdk_request") as sdk, self.assertRaisesRegex(AgentError, "invalid_model_request"):
            gateway.complete([], ROUTING_FUNCTIONS, role=None, budget=RunBudget(2, 5), emit=lambda _: None,
                             cancelled=lambda: False, function_name="unknown")
        sdk.assert_not_called()
