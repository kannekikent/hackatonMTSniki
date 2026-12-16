import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

from agent_core.provider.gemini import decode, payload_from_runtime
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget
from agent_core.runtime.gemini_quota import GeminiQuota


TOOL = {"name": "inspect_public_row", "description": "Read a public row.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}
NATIVE = {"role": "model", "parts": [{"functionCall": {"name": TOOL["name"], "args": {}, "id": "call-one"},
                                       "thoughtSignature": "b3BhcXVl"}]}


class GeminiTests(unittest.TestCase):
    def test_function_call_and_signature_are_replayed_exactly(self):
        response = SimpleNamespace(body={"candidates": [{"finishReason": "STOP", "content": NATIVE}]},
                                   allowed={TOOL["name"]}, forced=True)
        model, call = decode(response, lambda value: value, 4000)
        body = payload_from_runtime({"messages": [
            {"role": "system", "content": "System."}, {"role": "user", "content": "Lookup."}, model,
            {"role": "function", "name": call.name, "content": '{"value": 4}'},
        ], "functions": [TOOL], "function_call": {"name": TOOL["name"]}, "max_tokens": 640})
        self.assertEqual(body["contents"][1], NATIVE)
        result = body["contents"][2]["parts"][0]["functionResponse"]
        self.assertEqual(result, {"name": call.name, "id": "call-one", "response": {"value": 4}})
        self.assertEqual(body["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"], [call.name])

    def test_reset_discards_old_chain_and_none_disables_tools(self):
        body = payload_from_runtime({"messages": [
            {"role": "user", "content": "Old."}, {"role": "assistant", "gemini_content": NATIVE},
            {"role": "user", "content": '{"runtime_context_reset": true, "retained": "public"}'},
        ], "functions": [TOOL], "function_call": "none", "max_tokens": 640})
        self.assertEqual(len(body["contents"]), 1)
        self.assertNotIn("tools", body)
        self.assertNotIn("thoughtSignature", json.dumps(body))

    def test_orphan_and_undeclared_calls_fail(self):
        with self.assertRaisesRegex(AgentError, "invalid_model_request"):
            payload_from_runtime({"messages": [{"role": "function", "name": TOOL["name"], "content": "{}"}],
                                  "max_tokens": 640})
        response = SimpleNamespace(body={"candidates": [{"finishReason": "STOP", "content": NATIVE}]},
                                   allowed=set(), forced=False)
        with self.assertRaisesRegex(AgentError, "invalid_tool_arguments"):
            decode(response, lambda value: value, 4000)

    def test_gateway_counts_429_503_and_timeout_before_success(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {
            "AGENT_PROVIDER": "gemini", "GEMINI_API_KEY": "synthetic", "GEMINI_MODEL": "gemini-4-hydrogen",
            "GEMINI_EGRESS_MODE": "sota",
            "GEMINI_QUOTA_PATH": str(Path(root) / "rates"), "GEMINI_RPD": "10", "GEMINI_RPM": "20",
            "GEMINI_TPM": "100000", "GEMINI_INITIAL_USED": "0", "GEMINI_INITIAL_DAY": "2026-01-01",
        }):
            clock = [0.0]
            for retry_cases in ((429, 503), (httpx.ReadTimeout,)):
                events = []
                cases = iter([*retry_cases, 200])

                def respond(request):
                    status = next(cases)
                    if status is httpx.ReadTimeout:
                        raise status("synthetic timeout", request=request)
                    if status != 200:
                        return httpx.Response(status, json={"error": {}})
                    return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
                        "role": "model", "parts": [{"text": "done"}]}}], "usageMetadata": {
                            "promptTokenCount": 3, "candidatesTokenCount": 2, "thoughtsTokenCount": 1,
                            "totalTokenCount": 6}})

                budget = RunBudget(3, 10, clock=lambda: clock[0],
                                   sleeper=lambda duration: clock.__setitem__(0, clock[0] + duration))
                gateway = ModelGateway(GatewaySettings.from_env())
                client = httpx.Client(base_url=gateway.settings.base_url, transport=httpx.MockTransport(respond))
                with patch("agent_core.provider.gemini.gemini_client", return_value=client), \
                        patch("agent_core.provider.gemini.wait_for_sota"):
                    reply = gateway.complete([{"role": "user", "content": "Public fixture."}], [], role=None,
                                             budget=budget, emit=events.append, cancelled=lambda: False)
                gateway.close()
                self.assertEqual(reply.text, "done")
                self.assertEqual(budget.attempts, len(retry_cases) + 1)
                self.assertEqual(events[-1].data["completion_tokens"], 3)
            self.assertEqual(GeminiQuota().remaining(), 5)
