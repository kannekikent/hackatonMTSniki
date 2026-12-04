"""A03 review regressions. SDK responses here are offline test fixtures."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from contracts.types import ToolCall, ToolResult
from agent_core.agents.analyst.probe import ProtocolGateway, PublicProbeTools, run_probe
from agent_core.provider import ModelGateway, GatewaySettings
from agent_core.tests.runtime_support import CoreRuntime as AgentRuntime
from agent_core.tests.runtime_support import PLAN, Tools, Gate, context, response, settings


def reads():
    return [response(name="read_file", args={"path": path})
            for path in ("README.md", "src/analyze.py")]


class AnalystFinalTests(unittest.TestCase):
    def probe(self, replies, tools=None):
        gateway = ProtocolGateway(settings())
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            result = run_probe(gateway, tools=tools)
        return result, sdk

    def runtime(self, replies, tools=None, config=None, read_only=False):
        gateway = ModelGateway(config or settings())
        tools, gate = tools or Tools(), Gate()
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            outcome = AgentRuntime(gateway, read_only=read_only).run(context(), tools, lambda _: None, gate)
        return outcome, tools, gate, sdk

    def test_protocol_requires_successful_reads_and_continuation(self):
        result, sdk = self.probe([response(PLAN), *reads(), response("Inspected docs and existing source")])
        self.assertTrue(result["protocol_ok"])
        self.assertEqual(result["successful_reads"], ["README.md", "src/analyze.py"])
        self.assertEqual(result["results_delivered"], result["successful_reads"])
        self.assertTrue(result["diagnostic_completed"])
        self.assertFalse(result["outcome_succeeded"])
        self.assertFalse(result["product_e2e"])
        self.assertEqual(result["model_attempts"], 4)
        self.assertEqual(result["total_tokens"], 40)
        execution = sdk.call_args_list[1].args[0]
        self.assertEqual({f["name"] for f in execution["functions"]},
                         {"read_file", "list_files", "search_docs"})
        prompt = execution["messages"][0]["content"]
        self.assertIn("read-only diagnostic", prompt)
        self.assertNotIn("Modify existing", prompt)
        self.assertNotIn("runtime will write", json.dumps(execution["messages"]))

    def test_finished_failed_tool_is_not_protocol_success(self):
        tools = PublicProbeTools()
        with patch.object(tools, "call", return_value=ToolResult(False, "unavailable")):
            result, _ = self.probe([response(PLAN), *reads(), response("Cannot read files")], tools)
        self.assertFalse(result["protocol_ok"])
        self.assertEqual(result["results_delivered"], [])

    def test_one_read_or_listing_is_insufficient(self):
        for call in (reads()[0], response(name="list_files", args={"path": "."})):
            with self.subTest(call=call):
                result, _ = self.probe([response(PLAN), call, response("Done")])
                self.assertFalse(result["protocol_ok"])

    def test_consumed_results_do_not_hide_budget_exhaustion(self):
        result, _ = self.probe([response(PLAN), *reads(), *[reads()[0] for _ in range(5)]])
        self.assertTrue(result["continuation_observed"])
        self.assertFalse(result["protocol_ok"])
        self.assertEqual(result["error"], "max_calls_exceeded")

    def test_read_only_rejects_mutation_and_never_uses_gate(self):
        for call in (response(name="write_file", args={"path": "src/a.py", "content": "x=1"}),
                     response(name="run_command", args={"argv": ["python"], "cwd": ".", "timeout_s": 1})):
            with self.subTest(call=call):
                outcome, tools, gate, _ = self.runtime([response(PLAN), call], read_only=True)
                self.assertEqual(outcome.error, "read_only_tool_not_allowed")
                self.assertEqual(tools.calls, [])
                self.assertEqual(gate.calls, 0)

    def test_incomplete_provider_read_blocks_edit_and_gate(self):
        tools = Tools()
        tools.result = ToolResult(True, "file prefix", {"truncated": True})
        outcome, tools, gate, _ = self.runtime([
            response(PLAN), reads()[1],
            response(name="write_file", args={"path": "src/analyze.py", "content": "x=1"})], tools)
        self.assertEqual(outcome.error, "incomplete_file_content")
        self.assertEqual([c.name for c in tools.calls], ["read_file"])
        self.assertEqual(gate.calls, 0)

    def test_runtime_truncated_read_blocks_command_and_completion(self):
        for final in (response("Done"), response(name="run_command", args={
                "argv": ["python", "src/analyze.py"], "cwd": ".", "timeout_s": 1})):
            with self.subTest(final=final):
                tools = Tools()
                tools.result = ToolResult(True, "x" * 5000)
                outcome, tools, gate, sdk = self.runtime([response(PLAN), reads()[1], final], tools,
                                                        settings(max_tool_result_bytes=512))
                self.assertEqual(outcome.error, "incomplete_file_content")
                delivered = json.loads(sdk.call_args.args[0]["messages"][-1]["content"])
                self.assertTrue(delivered["truncated"])
                self.assertIn("Incomplete", delivered["notice"])
                self.assertEqual(len(tools.calls), 1)
                self.assertEqual(gate.calls, 0)

    def test_full_reread_recovers_from_incomplete_prefix(self):
        tools = Tools()
        with patch.object(tools, "call", side_effect=[ToolResult(True, "prefix", {"truncated": True}),
                                                     ToolResult(True, "complete source"), ToolResult(True, "written")]):
            outcome, _, gate, _ = self.runtime([response(PLAN), reads()[1], reads()[1], response("Report")], tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)

    def test_context_exhaustion_after_read_fails_before_next_request(self):
        tools = Tools()
        tools.result = ToolResult(True, "x" * 9000)
        outcome, tools, gate, sdk = self.runtime([response(PLAN), reads()[1]], tools,
            settings(max_context_bytes=10000, max_tool_result_bytes=12000))
        self.assertEqual(outcome.error, "context_limit_exceeded")
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(gate.calls, 0)

    def test_length_truncated_code_is_not_dispatched(self):
        outcome, tools, gate, _ = self.runtime([response(PLAN), response(
            name="write_file", args={"path": "src/analyze.py", "content": "def analyze("}, finish_reason="length")])
        self.assertEqual(outcome.error, "model_refused_or_truncated")
        self.assertEqual(tools.calls, [])
        self.assertEqual(gate.calls, 0)

    def test_generation_budget_is_configurable_and_sent_to_sdk(self):
        self.assertEqual(GatewaySettings("offline", "model").max_tokens, 4096)
        with patch.dict("os.environ", {"GIGACHAT_CREDENTIALS": "offline", "GIGACHAT_MODEL": "model",
                                       "GIGACHAT_MAX_TOKENS": "2048"}, clear=True):
            config = GatewaySettings.from_env()
        outcome, _, _, sdk = self.runtime([response(PLAN), response("Report")], config=config)
        self.assertTrue(outcome.succeeded)
        self.assertEqual([c.args[0]["max_tokens"] for c in sdk.call_args_list], [2048, 2048])
