"""Post-routing regressions and discovery protocol; SDK/commands are offline fixtures."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from gigachat.exceptions import ResponseError
from pydantic import BaseModel, ValidationError

from contracts.types import ToolResult
from agent_core.agents.analyst.discovery_probe import DeliveryGateway, PublicDiscoveryTools, run_probe
from agent_core.agents.analyst.workflow import REQUIRED, PLAN_FUNCTION
from agent_core.provider import ModelGateway
from agent_core.runtime.recovery import SAFE_CODES, STAGES
from agent_core.tests.runtime_support import PLAN, SECRET, response, settings, Gate
from agent_core.tests.test_coord07 import MemoryTools, discovery, write, finish, read, command, REVISED, SOURCE


def list_src():
    return response(name="list_files", args={"path": "src"})


class RuntimeProtocolTests(unittest.TestCase):
    def assert_native_history(self, sdk):
        for request in sdk.call_args_list:
            payload = request.args[0]
            names = {f["name"] for f in payload.get("functions", [])}
            history = payload["messages"]
            for index, message in enumerate(history):
                if message.get("function_call"):
                    self.assertIn(message["function_call"]["name"], names)
                    self.assertLess(index + 1, len(history))
                    self.assertEqual(history[index + 1]["role"], "function")
                    self.assertEqual(history[index + 1]["name"], message["function_call"]["name"])

    def execute(self, replies, **kwargs):
        from agent_core.tests.test_coord07 import Coord07Tests
        return Coord07Tests().execute(replies, **kwargs)

    def test_coord09_list_then_unknown_tool_is_corrected_before_dispatch(self):
        bad = response(name="read_project_file", args={"path": "README.md"})
        outcome, tools, _, sdk, events = self.execute([response(PLAN), list_src(), bad,
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertFalse(any(c.name == "read_project_file" for c in tools.calls))
        diagnostic = next(e.data["runtime"] for e in events if e.data.get("runtime", {}).get("code") == "unknown_tool")
        self.assertEqual(diagnostic["stage"], "tool_validation")
        self.assertEqual(diagnostic["phase"], "discovery")
        self.assertTrue(diagnostic["recoverable"])
        self.assertIsNone(diagnostic["tool_name"])
        self.assert_native_history(sdk)

    def test_coord09_list_then_invalid_arguments_is_corrected(self):
        bad = response(name="read_file", args={"filename": "README.md", "private": SECRET})
        outcome, tools, _, sdk, events = self.execute([response(PLAN), list_src(), bad,
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertFalse(any("filename" in c.args for c in tools.calls))
        self.assertNotIn(SECRET, repr(events))
        self.assertNotIn("private", json.dumps(sdk.call_args_list[3].args[0]["messages"][-1]))
        self.assert_native_history(sdk)

    def test_coord09_empty_third_response_is_corrected_at_decode_stage(self):
        outcome, _, _, sdk, events = self.execute([response(PLAN), list_src(), response(""),
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        diag = next(e.data["runtime"] for e in events if e.data.get("runtime", {}).get("code") == "empty_model_response")
        self.assertEqual(diag["stage"], "model_decode")
        self.assertEqual(diag["model_attempts"], 3)
        self.assert_native_history(sdk)

    def test_malformed_native_arguments_are_corrected_without_replaying_body(self):
        message = SimpleNamespace(model_dump=lambda **_: {"role": "assistant", "content": "",
            "function_call": {"name": "read_file", "arguments": "{" + SECRET}})
        malformed = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="function_call")], usage=None)
        outcome, _, _, sdk, events = self.execute([response(PLAN), list_src(), malformed,
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertNotIn(SECRET, repr(events))
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))
        self.assertTrue(any(e.data.get("runtime", {}).get("stage") == "model_decode" for e in events))
        self.assert_native_history(sdk)

    def test_protected_paths_remain_blocked_while_model_can_correct(self):
        bad = response(name="read_file", args={"path": ".env"})
        outcome, tools, _, sdk, _ = self.execute([response(PLAN), list_src(), bad,
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertFalse(any(c.args.get("path") == ".env" for c in tools.calls))
        self.assert_native_history(sdk)

    def test_out_of_stage_tool_is_not_dispatched_or_kept_in_native_history(self):
        outcome, tools, _, sdk, _ = self.execute([response(PLAN), write(), *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(sum(c.name == "write_file" and c.args["path"].startswith("src/") for c in tools.calls), 1)
        self.assert_native_history(sdk)

    def test_corrections_are_bounded_and_preserve_original_terminal_code(self):
        bad = response(name="wrong_tool", args={})
        outcome, tools, gate, sdk, events = self.execute([response(PLAN), list_src(), bad, bad, bad])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "unknown_tool")
        self.assertEqual(outcome.metrics["corrections"], 2)
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sdk.call_count, 5)
        self.assertEqual([c.name for c in tools.calls], ["list_files"])
        self.assertEqual(events[-1].data["runtime"]["stage"], "tool_validation")
        self.assertFalse(events[-1].data["runtime"]["recoverable"])

    def test_correction_cannot_bypass_model_budget(self):
        outcome, _, gate, sdk, _ = self.execute([response(PLAN), response(""), response("unused")], calls=2)
        self.assertEqual(outcome.error, "max_calls_exceeded")
        self.assertEqual(sdk.call_count, 2)
        self.assertEqual(gate.calls, 0)

    def test_new_corrections_share_the_existing_repair_limit_with_gate(self):
        from contracts.types import Check, GateReceipt
        gate = Gate([GateReceipt("negative", "a" * 64, (Check("public", False),))])
        outcome, _, gate, _, _ = self.execute([response(PLAN), response(""), *discovery()[1:], write(), *finish()],
                                               gate=gate, repairs=1)
        self.assertEqual(outcome.error, "gate_failed")
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertEqual(gate.calls, 1)

    def test_implementation_plan_preserves_history_schemas_and_forces_control_call(self):
        outcome, _, _, sdk, _ = self.execute([*discovery(), write(), *finish()])
        self.assertTrue(outcome.succeeded)
        plan_payload = sdk.call_args_list[6].args[0]
        self.assertEqual(plan_payload["function_call"], {"name": PLAN_FUNCTION})
        self.assertIn("read_file", {f["name"] for f in plan_payload["functions"]})
        self.assert_native_history(sdk)

    def test_native_plan_is_validated_without_dispatch_or_orphan_history(self):
        plan = response(name=PLAN_FUNCTION, args=json.loads(REVISED))
        outcome, tools, _, sdk, _ = self.execute([*discovery()[:-1], plan, write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertFalse(any(c.name == PLAN_FUNCTION for c in tools.calls))
        self.assert_native_history(sdk)

    def test_native_plan_rejects_other_tool_and_oversized_steps_before_correction(self):
        invalid = response(name=PLAN_FUNCTION, args={"steps": ["x" * 1025]})
        valid = response(name=PLAN_FUNCTION, args=json.loads(REVISED))
        outcome, tools, _, sdk, _ = self.execute([*discovery()[:-1], write(), invalid, valid, write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 2)
        self.assertEqual(sum(c.name == "write_file" and c.args["path"] == "src/analyze.py" for c in tools.calls), 1)
        self.assert_native_history(sdk)

    def test_malformed_research_plan_is_corrected_once(self):
        outcome, _, _, sdk, events = self.execute([*discovery()[:-1], response("not a plan"),
            response(REVISED), write(), *finish()])
        self.assertTrue(outcome.succeeded)
        diag = next(e.data["runtime"] for e in events if e.data.get("runtime", {}).get("code") == "invalid_implementation_plan")
        self.assertEqual(diag["stage"], "implementation_plan")
        self.assert_native_history(sdk)

    def test_failed_trusted_tool_result_still_has_matching_native_pair(self):
        tools = MemoryTools()
        tools.fail_once.add("analyze")
        outcome, _, _, sdk, _ = self.execute([*discovery(), write(), write(SOURCE + '# fixed\n'), *finish()], tools=tools)
        self.assertTrue(outcome.succeeded)
        self.assert_native_history(sdk)
        self.assertTrue(any(m.get("role") == "user" and "Runtime public verification" in m.get("content", "") and '"ok": false' in m["content"]
                            for c in sdk.call_args_list for m in c.args[0]["messages"]))

    def test_diagnostics_have_only_safe_code_stage_and_no_exception_body(self):
        tools = MemoryTools()
        with patch.object(tools, "call", return_value=object()):
            outcome, _, _, _, events = self.execute([response(PLAN), list_src()], tools=tools)
        self.assertEqual(outcome.error, "invalid_tool_result")
        diag = events[-1].data["runtime"]
        self.assertEqual(diag["stage"], "tool_dispatch")
        self.assertIn(diag["code"], SAFE_CODES)
        self.assertIn(diag["stage"], STAGES)
        self.assertNotIn(SECRET, repr(diag))

    def test_invalid_finish_reason_does_not_become_a_valid_call(self):
        outcome, _, _, _, events = self.execute([response(PLAN), list_src(),
            response("bogus", finish_reason="unexpected"), *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertTrue(any(e.data.get("runtime", {}).get("code") == "invalid_model_response" for e in events))

    def test_sdk_validation_error_is_normalized_and_corrected_without_secret(self):
        class Envelope(BaseModel):
            required: int
        try:
            Envelope.model_validate({"required": SECRET})
        except ValidationError as error:
            malformed = error
        outcome, _, _, sdk, events = self.execute([response(PLAN), list_src(), malformed,
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertNotIn(SECRET, repr(events))
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))
        self.assertTrue(any(e.data.get("runtime", {}).get("code") == "invalid_model_response" for e in events))

    def test_authorization_error_is_terminal_without_model_correction(self):
        failure = ResponseError("https://example.invalid", 401, None, SECRET)
        outcome, tools, gate, sdk, events = self.execute([response(PLAN), list_src(), failure])
        self.assertEqual(outcome.error, "authentication_failed")
        self.assertEqual(outcome.metrics["corrections"], 0)
        self.assertEqual(sdk.call_count, 3)
        self.assertEqual([c.name for c in tools.calls], ["list_files"])
        self.assertEqual(gate.calls, 0)
        self.assertNotIn(SECRET, repr(events))

    def test_guided_discovery_rejects_a_repeat_of_another_file(self):
        outcome, tools, _, sdk, events = self.execute([response(PLAN), list_src(), read("src/analyze.py"),
            *discovery()[1:], write(), *finish()])
        self.assertTrue(outcome.succeeded)
        reads = [c for c in tools.calls if c.name == "read_file"]
        self.assertEqual(reads[0].args["path"], "README.md")
        self.assertEqual(sdk.call_args_list[2].args[0]["function_call"], {"name": "read_file"})
        self.assertTrue(any(e.data.get("runtime", {}).get("code") == "discovery_step_required" for e in events))
        self.assert_native_history(sdk)

    def test_guided_discovery_uses_the_actual_next_byte_offset(self):
        tools = MemoryTools()
        tools.files["schemas/advertising.json"] = " " * 8000 + "{}"
        replies = [response(PLAN), list_src(), read("README.md"), read("schemas/advertising.json"),
                   read("schemas/advertising.json", offset=7000), read("src/analyze.py"),
                   read("tests/test_analysis.py"), read("data/smoke.json"), response(REVISED), write(), *finish()]
        outcome, _, _, sdk, _ = self.execute(replies, tools=tools)
        self.assertTrue(outcome.succeeded)
        page_payload = sdk.call_args_list[4].args[0]
        self.assertEqual(page_payload["function_call"], {"name": "read_file"})
        self.assertIn('"offset": 7000', page_payload["messages"][-1]["content"])
        self.assert_native_history(sdk)

    def test_guided_read_defaults_missing_offset_from_verified_progress(self):
        tools = MemoryTools()
        tools.files["schemas/advertising.json"] = " " * 8000 + "{}"
        replies = [response(PLAN), list_src(), read("README.md"), read("schemas/advertising.json"),
                   read("schemas/advertising.json"), read("src/analyze.py"),
                   read("tests/test_analysis.py"), read("data/smoke.json"), response(REVISED), write(), *finish()]
        outcome, _, _, sdk, _ = self.execute(replies, tools=tools)
        self.assertTrue(outcome.succeeded)
        pages = [c for c in tools.calls if c.args.get("path") == "schemas/advertising.json"]
        self.assertEqual([c.args["offset"] for c in pages], [0, 7000])
        self.assertEqual(outcome.metrics["corrections"], 0)
        self.assert_native_history(sdk)

    def test_guided_read_never_replaces_explicit_wrong_offset(self):
        tools = MemoryTools()
        tools.files["schemas/advertising.json"] = " " * 8000 + "{}"
        replies = [response(PLAN), list_src(), read("README.md"), read("schemas/advertising.json"),
                   read("schemas/advertising.json", offset=0), read("schemas/advertising.json"),
                   read("src/analyze.py"), read("tests/test_analysis.py"), read("data/smoke.json"),
                   response(REVISED), write(), *finish()]
        outcome, _, _, _, _ = self.execute(replies, tools=tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        pages = [c for c in tools.calls if c.args.get("path") == "schemas/advertising.json"]
        self.assertEqual([c.args["offset"] for c in pages], [0, 7000])


class DiscoveryProtocolTests(unittest.TestCase):
    def test_delivery_tracks_defaulted_continuation_without_rewriting_native_call(self):
        from gigachat.models import Chat
        tools, gateway = PublicDiscoveryTools(), DeliveryGateway(settings())
        tools.files["schemas/advertising.json"] = b" " * 8000 + b"{}"
        calls = [0]
        def sdk(payload, *unused):
            Chat.model_validate(payload)
            calls[0] += 1
            if calls[0] == 1:
                return response(name="classify_task", args=json.loads(PLAN))
            if not tools.listed_src:
                return list_src()
            for path in REQUIRED:
                if not tools.reads.complete(path):
                    return read(path)
            if not tools.reads.sampled:
                return read("data/smoke.json")
            return response(name=PLAN_FUNCTION, args=json.loads(REVISED))
        with patch.object(gateway, "_sdk_request", side_effect=sdk) as mocked:
            summary = run_probe(gateway, tools=tools, emit=lambda _: None)
        self.assertTrue(summary["protocol_ok"])
        self.assertEqual(set(summary["full_results_delivered"]), set(REQUIRED))
        self.assertEqual([c.args["offset"] for c in tools.calls
                          if c.args.get("path") == "schemas/advertising.json"], [0, 7000])
        for request in mocked.call_args_list:
            for message in request.args[0]["messages"]:
                if message.get("function_call", {}).get("name") == "read_file":
                    self.assertEqual(set(message["function_call"]["arguments"]), {"path"})

    def test_public_schema_fits_one_bounded_result(self):
        from agent_core.runtime.reading import ReadTracker
        from agent_core.runtime.runner import AgentRuntime
        from contracts.types import ToolCall
        tools = PublicDiscoveryTools()
        call = ReadTracker().request(ToolCall("read_file", {"path": "schemas/advertising.json"}))
        result = tools.call(call)
        content = AgentRuntime(DeliveryGateway(settings()))._tool_content(result)
        self.assertTrue(tools.reads.complete(call.args["path"]))
        self.assertFalse(json.loads(content).get("truncated", False))
        self.assertLessEqual(len(content.encode("utf-8")), 8192)

    def test_full_public_discovery_delivers_pages_and_never_mutates_or_gates(self):
        tools, gateway, logs = PublicDiscoveryTools(), DeliveryGateway(settings()), []
        calls = [0]
        def sdk(payload, *unused):
            calls[0] += 1
            if calls[0] == 1:
                return response(name="classify_task", args=json.loads(PLAN))
            if not tools.listed_src:
                return list_src()
            for path in REQUIRED:
                if not tools.reads.complete(path):
                    entry = tools.reads.files.get(path)
                    return read(path, offset=entry.next_offset if entry else 0, limit=4096)
            if not tools.reads.sampled:
                return read("data/smoke.json", limit=1024)
            return response(REVISED)
        with patch.object(gateway, "_sdk_request", side_effect=sdk) as mocked:
            summary = run_probe(gateway, tools=tools, emit=logs.append)
        self.assertTrue(summary["protocol_ok"])
        self.assertEqual(set(summary["full_reads"]), set(REQUIRED))
        self.assertEqual(set(summary["full_results_delivered"]), set(REQUIRED))
        self.assertTrue(summary["bounded_input_delivered"])
        self.assertTrue(summary["implementation_plan_observed"])
        self.assertFalse(summary["outcome_succeeded"])
        self.assertFalse(summary["product_e2e"])
        self.assertTrue(all(c.name in ("list_files", "read_file", "search_docs") for c in tools.calls))
        self.assertLessEqual(summary["sample_bytes"], 1024)
        self.assertEqual(mocked.call_args.args[0]["function_call"], {"name": PLAN_FUNCTION})

    def test_partial_discovery_cannot_be_reported_as_protocol_success(self):
        gateway, tools, logs = DeliveryGateway(settings()), PublicDiscoveryTools(), []
        with patch.object(gateway, "_sdk_request", side_effect=[response(PLAN), list_src(), response("Done"), response("Done"), response("Done")]):
            summary = run_probe(gateway, tools=tools, emit=logs.append)
        self.assertFalse(summary["protocol_ok"])
        self.assertFalse(summary["implementation_plan_observed"])
        self.assertEqual(summary["error"], "execution_not_verified")
