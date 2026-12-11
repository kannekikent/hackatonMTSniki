from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from contracts.types import Check, EventKind, GateReceipt, Role, ToolCall, ToolResult
from agent_core.entrypoint import run_agent
from agent_core.provider import ModelGateway
from agent_core.tests.runtime_support import CoreRuntime as AgentRuntime
from agent_core.runtime.tools import validate_call
from agent_core.runtime.budget import AgentError
from agent_core.tests.runtime_support import Clock, Gate, PLAN, SECRET, Tools, context, response, settings


class RuntimeTests(unittest.TestCase):
    def test_cancellation_on_tool_started_prevents_dispatch(self):
        gateway = ModelGateway(settings())
        tools = Tools()

        def emit(event):
            if event.kind == EventKind.TOOL_STARTED:
                tools.cancel = True

        with patch.object(gateway, "_sdk_request", side_effect=[
            response(PLAN), response(name="read_file", args={"path": "src/a.py"})
        ]):
            outcome = AgentRuntime(gateway).run(context(), tools, emit, Gate())
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "cancelled")
        self.assertEqual(tools.calls, [])

    def test_cancellation_port_error_is_not_exposed(self):
        tools = Tools()
        with patch.object(tools, "cancelled", side_effect=AgentError(SECRET)):
            outcome = run_agent(context(), tools, lambda _: None, Gate())
            self.assertEqual(outcome.error, "cancellation_check_failed")
            outcome, _, _, _, sdk = self.execute([], tools=tools)
            self.assertEqual(outcome.error, "cancellation_check_failed")
            sdk.assert_not_called()

    def execute(self, replies, *, run_context=None, tools=None, gate=None, config=None, clock=None):
        gateway = ModelGateway(config or settings())
        tools = tools or Tools()
        gate = gate or Gate()
        events = []
        clock = clock or Clock()
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            outcome = AgentRuntime(gateway, clock=clock, sleeper=clock.sleep).run(
                run_context or context(), tools, events.append, gate)
        return outcome, tools, gate, events, sdk

    def test_normal_response_writes_report_then_checks_gate(self):
        tools = Tools()
        gate = Gate()
        observed = []
        tools.after_call = lambda: observed.append("tool")
        gate.after_check = lambda: observed.append("gate")
        outcome, tools, gate, events, sdk = self.execute(
            [response(PLAN), response("Final report")], tools=tools, gate=gate)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.role, Role.ANALYST)
        self.assertEqual(outcome.receipt_id, "receipt")
        self.assertEqual(outcome.report_path, "reports/report.md")
        self.assertEqual(observed, ["tool", "gate"])
        self.assertEqual(tools.calls[-1], ToolCall("write_file", {
            "path": "reports/report.md", "content": "Final report"}))
        self.assertEqual(gate.calls, 1)
        self.assertEqual(sdk.call_count, 2)
        self.assertIn(EventKind.PLAN, [e.kind for e in events])
        self.assertEqual(events[-1].kind, EventKind.GATE)

    def test_tool_roundtrip_and_roles(self):
        outcome, tools, gate, events, sdk = self.execute([
            response(PLAN), response(name="read_file", args={"path": "src/source.py"}),
            response("done"),
        ], config=settings(role_models={Role.ANALYST: "analyst-model"}))
        self.assertTrue(outcome.succeeded)
        payloads = [call.args[0] for call in sdk.call_args_list]
        self.assertEqual([p["model"] for p in payloads], ["offline-base", "analyst-model", "analyst-model"])
        history = payloads[-1]["messages"]
        self.assertEqual(history[-2]["function_call"]["name"], "read_file")
        self.assertEqual(history[-1]["role"], "function")
        self.assertEqual(json.loads(history[-1]["content"])["data"], {"rows": 3})
        self.assertEqual([call.name for call in tools.calls], ["read_file", "write_file"])

    def test_unknown_tool_and_invalid_arguments_never_reach_port(self):
        for name, args, expected in (
            ("shell", {}, "unknown_tool"),
            ("read_file", {"path": 42}, "invalid_tool_path"),
            ("write_file", {"path": "src/a.py"}, "invalid_tool_arguments"),
            ("run_command", {"argv": ["python"], "cwd": ".", "timeout_s": True}, "invalid_tool_arguments"),
        ):
            with self.subTest(name=name):
                outcome, tools, gate, _, _ = self.execute([response(PLAN), response(name=name, args=args)])
                self.assertFalse(outcome.succeeded)
                self.assertEqual(outcome.error, expected)
                self.assertEqual(tools.calls, [])
                self.assertEqual(gate.calls, 0)

    def test_all_five_tool_schemas_and_command_timeout_cap(self):
        cases = [ToolCall("search_docs", {"query": "schema"}),
                 ToolCall("list_files", {"path": "."}),
                 ToolCall("read_file", {"path": "src/a.py"}),
                 ToolCall("write_file", {"path": "src/a.py", "content": "candidate"}),
                 ToolCall("run_command", {"argv": ["python", "src/a.py"], "cwd": ".", "timeout_s": 99})]
        for call in cases:
            with self.subTest(tool=call.name):
                validated = validate_call(call, ("src/", "reports/"), 2)
                if call.name == "run_command":
                    self.assertEqual(validated.args["timeout_s"], 2)
                else:
                    self.assertEqual(validated, call)

    def test_paths_reject_traversal_secrets_tests_and_outside_writes(self):
        for path in ("../outside.py", "C:/file", "/etc/passwd", "src/../../escape", "src/.env",
                     "src/.git/config", "src/hidden_tests/a.py", "src/tests/a.py", "other/a.py"):
            with self.subTest(path=path), self.assertRaises(AgentError):
                validate_call(ToolCall("write_file", {"path": path, "content": "x"}), ("src/",), 1)

    def test_max_calls_includes_planning_and_tool_continuation(self):
        outcome, tools, gate, _, sdk = self.execute([
            response(PLAN), response(name="list_files", args={"path": "."}), response("unused"),
        ], run_context=context(max_calls=2))
        self.assertEqual(outcome.error, "max_calls_exceeded")
        self.assertFalse(outcome.succeeded)
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(gate.calls, 0)

    def test_cancel_before_start(self):
        tools = Tools()
        tools.cancel = True
        outcome, tools, gate, _, sdk = self.execute([], tools=tools)
        self.assertEqual(outcome.error, "cancelled")
        sdk.assert_not_called()
        self.assertEqual(tools.calls, [])

    def test_cancel_during_tool_and_during_gate(self):
        tools = Tools()
        tools.after_call = lambda: setattr(tools, "cancel", True)
        outcome, _, gate, _, sdk = self.execute([
            response(PLAN), response(name="read_file", args={"path": "src/a.py"})
        ], tools=tools)
        self.assertEqual(outcome.error, "cancelled")
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sdk.call_count, 2)
        tools = Tools()
        gate = Gate()
        gate.after_check = lambda: setattr(tools, "cancel", True)
        outcome, _, _, _, _ = self.execute([response(PLAN), response("done")], tools=tools, gate=gate)
        self.assertEqual(outcome.error, "cancelled")
        self.assertFalse(outcome.succeeded)

    def test_tool_elapsed_time_exhausts_run_budget(self):
        clock = Clock()
        tools = Tools()
        tools.after_call = lambda: setattr(clock, "now", 10)
        outcome, _, gate, _, _ = self.execute([
            response(PLAN), response(name="read_file", args={"path": "src/a.py"})
        ], tools=tools, clock=clock)
        self.assertEqual(outcome.error, "timeout")
        self.assertEqual(gate.calls, 0)

    def test_empty_negative_unavailable_and_invalid_gate(self):
        cases = [
            (GateReceipt("receipt", "a" * 64, ()), "empty_gate"),
            (GateReceipt("receipt", "a" * 64, (Check("checks", False),)), "gate_failed"),
            (RuntimeError(SECRET), "gate_unavailable"),
            (GateReceipt("receipt", "bad-digest", (Check("checks", True),)), "invalid_gate_receipt"),
            (GateReceipt("", "a" * 64, (Check("checks", True),)), "invalid_gate_receipt"),
        ]
        for receipt, expected in cases:
            with self.subTest(expected=expected):
                outcome, _, _, events, _ = self.execute([response(PLAN), response("done")],
                                                        gate=Gate([receipt]))
                self.assertFalse(outcome.succeeded)
                self.assertIsNone(outcome.receipt_id)
                self.assertEqual(outcome.error, expected)
                self.assertNotIn(SECRET, repr(events))

    def test_bounded_repair_and_no_calls_after_successful_gate(self):
        failed = GateReceipt("fail", "b" * 64, (Check("hidden", False, SECRET),))
        passed = GateReceipt("pass", "a" * 64, (Check("checks", True),))
        outcome, tools, gate, events, sdk = self.execute([
            response(PLAN), response("first report"), response("repaired report"),
        ], run_context=context(max_repairs=1), gate=Gate([failed, passed]))
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.receipt_id, "pass")
        self.assertEqual(outcome.metrics["repairs"], 1)
        self.assertEqual(gate.calls, 2)
        self.assertEqual(len(tools.calls), 2)
        self.assertEqual(sdk.call_count, 3)
        self.assertEqual(events[-1].kind, EventKind.GATE)
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))

    def test_repair_exhaustion(self):
        failed = GateReceipt("fail", "b" * 64, (Check("checks", False),))
        outcome, _, gate, _, _ = self.execute([
            response(PLAN), response("first"), response("second"),
        ], run_context=context(max_repairs=1), gate=Gate([failed]))
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "gate_failed")
        self.assertEqual(gate.calls, 2)

    def test_tool_result_is_bounded_and_history_fails_closed(self):
        tools = Tools()
        tools.result = ToolResult(True, "x" * 20000, {"large": "y" * 20000})
        outcome, _, _, _, sdk = self.execute([
            response(PLAN), response(name="read_file", args={"path": "src/a.py"}), response("done"),
        ], tools=tools, config=settings(max_tool_result_bytes=256))
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "incomplete_file_content")
        content = sdk.call_args.args[0]["messages"][-1]["content"]
        self.assertLessEqual(len(content.encode()), 256)
        self.assertTrue(json.loads(content)["truncated"])
        run_context = context()
        run_context = replace(run_context, task=replace(run_context.task, description="x" * 4000))
        outcome, _, _, _, sdk = self.execute([], run_context=run_context,
                                             config=settings(max_context_bytes=1024))
        self.assertEqual(outcome.error, "context_limit_exceeded")
        sdk.assert_not_called()

    def test_no_secret_in_events_report_or_tool_feedback(self):
        tools = Tools()
        tools.result = ToolResult(True, SECRET)
        plan = json.dumps({"role": "analyst", "supported": True, "reason_category": "within_scope", "steps": [SECRET]})
        outcome, tools, _, events, sdk = self.execute([
            response(plan), response(name="read_file", args={"path": "src/a.py"}), response(SECRET),
        ], tools=tools)
        self.assertTrue(outcome.succeeded)
        self.assertNotIn(SECRET, repr(events))
        self.assertNotIn(SECRET, repr(tools.calls))
        self.assertNotIn(SECRET, repr(outcome))
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))

    def test_report_write_failure_and_forbidden_report_path(self):
        tools = Tools()
        tools.result = ToolResult(False, "failure")
        outcome, _, gate, _, _ = self.execute([response(PLAN), response("report")], tools=tools)
        self.assertEqual(outcome.error, "report_write_failed")
        self.assertEqual(gate.calls, 0)
        ctx = context()
        ctx = replace(ctx, task=replace(ctx.task, allowed_paths=("src/",)))
        outcome, tools, gate, _, _ = self.execute([response(PLAN), response("report")], run_context=ctx)
        self.assertEqual(outcome.error, "write_outside_allowed_paths")
        self.assertEqual(tools.calls, [])
        self.assertEqual(gate.calls, 0)

    def test_invalid_plan_and_invalid_port_result(self):
        for plan, code in (("claim success", "routing_invalid_json"),
                           ('{"role":"admin","supported":true,"reason_category":"within_scope","steps":["x"]}', "routing_invalid_role"),
                           ('{"role":"analyst","supported":true,"reason_category":"within_scope","steps":[]}', "routing_invalid_steps")):
            with self.subTest(plan=plan):
                outcome, tools, gate, _, _ = self.execute([response(plan), response(plan)])
                self.assertFalse(outcome.succeeded)
                self.assertEqual(outcome.error, code)
                self.assertEqual(tools.calls, [])
        tools = Tools()
        tools.result = "untrusted result"
        outcome, _, _, _, _ = self.execute([
            response(PLAN), response(name="read_file", args={"path": "src/a.py"})
        ], tools=tools)
        self.assertEqual(outcome.error, "invalid_tool_result")

    def test_event_sink_failure_cannot_report_success(self):
        gateway = ModelGateway(settings())

        def broken_sink(_):
            raise RuntimeError(SECRET)

        with patch.object(gateway, "_sdk_request", return_value=response(PLAN)):
            outcome = AgentRuntime(gateway).run(context(), Tools(), broken_sink, Gate())
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "event_sink_failed")
        self.assertNotIn(SECRET, repr(outcome))

    def test_normal_entrypoint_and_client_cleanup(self):
        gateway = ModelGateway(settings())
        events = []
        with patch("agent_core.entrypoint.GatewaySettings.from_env", return_value=settings()), patch(
            "agent_core.entrypoint.ModelGateway", return_value=gateway
        ), patch("agent_core.entrypoint.AgentRuntime", AgentRuntime), patch.object(gateway, "_sdk_request", side_effect=[response(PLAN), response("report")]), patch.object(
            gateway, "close"
        ) as close:
            outcome = run_agent(context(), Tools(), events.append, Gate())
        self.assertTrue(outcome.succeeded)
        close.assert_called_once_with()

    def test_entrypoint_missing_config_and_cancellation(self):
        with patch.dict("os.environ", {}, clear=True):
            outcome = run_agent(context(), Tools(), lambda _: None, Gate())
        self.assertEqual(outcome.error, "missing_provider_configuration")
        tools = Tools()
        tools.cancel = True
        outcome = run_agent(context(), tools, lambda _: None, Gate())
        self.assertEqual(outcome.error, "cancelled")
