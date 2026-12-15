"""COORD-07 regressions. All model/command/gate outcomes in this suite are offline fixtures."""
from codecs import utf_8_decode
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from contracts.types import Check, GateReceipt, ToolCall, ToolResult
from agent_core.entrypoint import run_agent
from agent_core.provider import ModelGateway
from agent_core.runtime.budget import AgentError
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime
from agent_core.runtime.tools import FUNCTIONS, validate_call
from agent_core.agents.analyst.workflow import ANALYZE, PUBLIC_TESTS, AnalystWorkflow
from agent_core.tests.runtime_support import Gate, PLAN, SECRET, context, response, settings


SOURCE = 'import json\ndef analyze(data):\n    return {}\ndef main():\n    pass\n'
REVISED = '{"steps":["Preserve CLI and implement from inspected schema", "Run public commands", "Read artifacts"]}'


def read(path, **kw):
    return response(name="read_file", args={"path": path, **kw})


def command(kind="analyze", cwd=".", timeout=45):
    return response(name="run_command", args={"argv": ["python", "-I", "-B", *ANALYZE] if kind == "analyze"
                    else ["python", "-B", *PUBLIC_TESTS], "cwd": cwd, "timeout_s": timeout})


def write(text=SOURCE + '# edited\n'):
    return response(name="write_file", args={"path": "src/analyze.py", "content": text})


def discovery():
    return [response(PLAN), *[read(p) for p in (
        "README.md", "schemas/advertising.json", "src/analyze.py", "tests/test_analysis.py", "data/smoke.json")],
        response(REVISED)]


def finish():
    return [response("Offline fixture report")]


class MemoryTools:
    """Test-only B04-shaped Port. It never executes a candidate or accesses host files."""
    def __init__(self):
        self.files = {"README.md": "Public project instructions", "schemas/advertising.json": '{"tables":{}}',
                      "src/analyze.py": SOURCE, "tests/test_analysis.py": "# public test fixture\n",
                      "data/smoke.json": '{"tables":[' + 'x' * 135520 + ']}'}
        self.calls = []
        self.fail_once = set()
        self.always_fail = set()
        self.cancel = False
        self.after_call = None
        self.omit_metrics = False

    def cancelled(self):
        return self.cancel

    def call(self, call):
        self.calls.append(call)
        if self.after_call:
            self.after_call(call)
        if call.name == "read_file":
            if call.args["path"] not in self.files:
                return ToolResult(False, "file unavailable")
            raw = self.files[call.args["path"]].encode()
            offset, limit = call.args.get("offset", 0), call.args.get("limit", 7000)
            try:
                text, consumed = utf_8_decode(raw[offset:offset + limit], "strict", offset + limit >= len(raw))
            except UnicodeError:
                return ToolResult(False, "invalid UTF-8 offset")
            if raw[offset:] and not consumed:
                return ToolResult(False, "limit_splits_character")
            end = offset + consumed
            return ToolResult(True, text, {"offset": offset, "next_offset": end if end < len(raw) else None,
                                          "total_bytes": len(raw), "truncated": end < len(raw)})
        if call.name == "write_file":
            self.files[call.args["path"]] = call.args["content"]
            return ToolResult(True, "File written")
        if call.name == "run_command":
            if call.args["cwd"] != ".":
                return ToolResult(False, "tool_request_rejected")
            kind = "tests" if "unittest" in call.args["argv"] else "analyze"
            if kind in self.fail_once or kind in self.always_fail:
                self.fail_once.discard(kind)
                return ToolResult(False, "Sandbox public execution failed " + SECRET, {"exit_code": 1})
            if kind == "analyze":
                if not self.omit_metrics:
                    self.files["reports/metrics.json"] = '{"offline_fixture":true}'
                self.files["reports/report.md"] = "Generated offline test artifact"
            return ToolResult(True, "Offline test execution fixture", {"exit_code": 0})
        return ToolResult(True, "\n".join(self.files))


class Coord07Tests(unittest.TestCase):
    def execute(self, replies, tools=None, gate=None, *, entrypoint=False, calls=30, repairs=2):
        gateway = ModelGateway(settings())
        tools, gate, events = tools or MemoryTools(), gate or Gate(), []
        ctx = context(max_calls=calls, max_repairs=repairs)
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk, patch(
                "agent_core.entrypoint.GatewaySettings.from_env", return_value=settings()), patch(
                "agent_core.entrypoint.ModelGateway", return_value=gateway):
            outcome = (run_agent(ctx, tools, events.append, gate) if entrypoint else
                       AgentRuntime(gateway).run(ctx, tools, events.append, gate))
        return outcome, tools, gate, sdk, events

    def test_production_entrypoint_enforces_complete_workflow(self):
        outcome, tools, gate, sdk, events = self.execute(
            [response(PLAN), response(REVISED), write(), *finish()], entrypoint=True)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        self.assertEqual(sdk.call_count, 3)
        self.assertEqual(tools.calls[-1].args["path"], "reports/report.md")
        phases = [e.data.get("phase") for e in events if e.kind == "plan"]
        self.assertIn("implementation", phases)
        self.assertEqual(events[-1].kind, "gate")

    def test_coord07_cwd_src_rejected_before_port_and_model_can_correct(self):
        outcome, tools, _, sdk, _ = self.execute([*discovery(), write(), command(cwd="src", timeout=1190), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertTrue(all(c.args["cwd"] == "." for c in tools.calls if c.name == "run_command"))
        payloads = [json.dumps(c.args[0]) for c in sdk.call_args_list]
        self.assertFalse(any("root_cwd_required" in p for p in payloads))  # gate starts before another model call
        with self.assertRaisesRegex(AgentError, "root_cwd_required"):
            validate_call(ToolCall("run_command", {"argv": ["python", "-I", "-B", *ANALYZE],
                          "cwd": "src", "timeout_s": 1190}), ("src/",), 1200)

    def test_repeated_bad_command_ignores_decreasing_timeout(self):
        outcome, tools, gate, _, _ = self.execute([*discovery(), write(),
            command(cwd="src", timeout=1190), command(cwd="src", timeout=1185)])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        self.assertTrue(all(c.args["cwd"] == "." for c in tools.calls if c.name == "run_command"))

    def test_same_failed_execution_needs_a_real_source_repair(self):
        tools = MemoryTools()
        tools.always_fail.add("analyze")
        outcome, _, gate, _, _ = self.execute([*discovery(), write(), command(), command(timeout=40)], tools)
        self.assertEqual(outcome.error, "tool_not_available")
        self.assertEqual(gate.calls, 0)

    def test_edit_before_research_is_not_dispatched(self):
        outcome, tools, gate, sdk, _ = self.execute([response(PLAN), read("src/analyze.py"),
            write(), response("Done"), response("Done"), response("Done")])
        self.assertEqual(outcome.error, "execution_not_verified")
        self.assertFalse(any(c.name == "write_file" for c in tools.calls))
        self.assertEqual(gate.calls, 0)
        self.assertIn("research_required", json.dumps(sdk.call_args_list[-2].args[0]))

    def test_research_feedback_allows_recovery(self):
        prefix = [response(PLAN), read("src/analyze.py"), write(), read("README.md"),
                  read("schemas/advertising.json"), read("tests/test_analysis.py"), read("data/smoke.json"), response(REVISED)]
        outcome, tools, _, _, _ = self.execute([*prefix, write(), *finish()])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(sum(c.name == "write_file" and c.args["path"].startswith("src/") for c in tools.calls), 1)

    def test_coord07_actual_invalid_source_never_reaches_port(self):
        bad = (Path(__file__).parent / "fixtures/coord07-source-UNVERIFIED.txt").read_text(encoding="utf-8")
        outcome, tools, gate, sdk, _ = self.execute([*discovery(), write(bad), response("Done"), response("Done")])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == "write_file" for c in tools.calls))
        self.assertIn("invalid_python_syntax", json.dumps(sdk.call_args.args[0]))

    def test_missing_imports_and_quoted_program_are_rejected(self):
        for bad, error in (("from public_schema import PUBLIC_SCHEMA\n" + SOURCE, "unverified_import"),
                           (repr(SOURCE), "incomplete_python_source"), ("def analyze(", "invalid_python_syntax")):
            with self.subTest(error=error):
                outcome, tools, gate, sdk, _ = self.execute([*discovery(), write(bad), response("Done"), response("Done")])
                self.assertFalse(outcome.succeeded)
                self.assertEqual(gate.calls, 0)
                self.assertFalse(any(c.name == "write_file" for c in tools.calls))
                self.assertIn(error, json.dumps(sdk.call_args.args[0]))

    def test_length_truncated_source_remains_rejected(self):
        clipped = response(name="write_file", args={"path": "src/analyze.py", "content": SOURCE}, finish_reason="length")
        outcome, tools, gate, _, _ = self.execute([*discovery(), clipped])
        self.assertEqual(outcome.error, "model_refused_or_truncated")
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == "write_file" for c in tools.calls))

    def test_failed_execution_never_finalizes(self):
        tools = MemoryTools()
        tools.always_fail.add("analyze")
        outcome, tools, gate, sdk, events = self.execute([*discovery(), write(), command(), response("Passed"), response("Passed"), response("Passed")], tools)
        self.assertEqual(outcome.error, "execution_not_verified")
        self.assertEqual(gate.calls, 0)
        self.assertNotIn(SECRET, repr(events) + repr(outcome))
        self.assertNotIn(SECRET, json.dumps(sdk.call_args.args[0]))

    def test_unsupported_command_never_reaches_controller(self):
        bad = response(name="run_command", args={"argv": ["python", "-c", "print('bypass')"], "cwd": ".", "timeout_s": 1})
        outcome, tools, gate, sdk, _ = self.execute([*discovery(), bad, bad, bad])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertTrue(all(c.args["cwd"] == "." for c in tools.calls if c.name == "run_command"))
        self.assertIn("tool_not_available", json.dumps(sdk.call_args.args[0]))

    def test_failed_source_write_invalidates_previous_execution_evidence(self):
        tools = MemoryTools()
        original = tools.call
        writes = [0]
        def call(request):
            if request.name == "write_file" and request.args["path"] == "src/analyze.py":
                writes[0] += 1
                if writes[0] == 2:
                    return ToolResult(False, "write failed")
            return original(request)
        with patch.object(tools, "call", side_effect=call):
            outcome, _, gate, _, _ = self.execute([*discovery(), write(), command(), command("tests"),
                write(SOURCE + '# changed\n'), read("reports/metrics.json"), read("reports/report.md"),
                response("Done"), response("Done")], tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        self.assertEqual(writes[0], 1)

    def test_repair_after_execution_failure_rechecks_both_commands(self):
        tools = MemoryTools()
        tools.fail_once.add("analyze")
        outcome, tools, _, _, _ = self.execute([*discovery(), write(), write(SOURCE + '# repaired\n'), *finish()], tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(sum(c.name == "run_command" for c in tools.calls), 3)

    def test_new_source_edit_invalidates_old_successful_checks(self):
        outcome, _, gate, _, _ = self.execute([*discovery(), write(), command(), command("tests"),
            write(SOURCE + '# newer edit\n'), read("reports/metrics.json"), read("reports/report.md"), response("Done"), response("Done")])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)

    def test_missing_metrics_and_direct_metric_fabrication_cannot_finalize(self):
        tools = MemoryTools()
        tools.omit_metrics = True
        fabricate = response(name="write_file", args={"path": "reports/metrics.json", "content": "{}"})
        outcome, tools, gate, _, _ = self.execute([*discovery(), write(), fabricate, *finish(), response("Done")], tools)
        self.assertFalse(outcome.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == "write_file" and c.args["path"].endswith("metrics.json") for c in tools.calls))

    def test_negative_gate_requires_reverification_and_success_stops_mutations(self):
        failed = GateReceipt("negative", "b" * 64, (Check("artifacts", False, "PRIVATE_EXPECTED_VALUE"),))
        gate = Gate([failed, Gate().receipts[0]])
        outcome, tools, gate, sdk, events = self.execute([*discovery(), write(), *finish(), write(SOURCE + '# gate repaired\n'), *finish()], gate=gate)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 2)
        self.assertEqual(sum(c.name == "run_command" for c in tools.calls), 4)
        self.assertEqual(events[-1].kind, "gate")
        self.assertNotIn("PRIVATE_EXPECTED_VALUE", json.dumps(sdk.call_args.args[0]))

    def test_negative_gate_delivers_fixed_c07_category_to_repair_request(self):
        failed = GateReceipt("negative", "b" * 64,
            (Check("ml_preprocessing_provenance", False, "PRIVATE_FIT_IDS"),))
        gate = Gate([failed, Gate().receipts[0]])
        outcome, _, gate, sdk, _ = self.execute(
            [*discovery(), write(), *finish(), write(SOURCE + '# repaired\n'), *finish()], gate=gate)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 2)
        delivered = json.dumps([call.args[0]["messages"] for call in sdk.call_args_list])
        self.assertIn('ml_preprocessing_provenance', delivered)
        self.assertIn('preprocessing provenance', delivered)
        self.assertNotIn('PRIVATE_FIT_IDS', delivered)

    def test_tool_failure_can_be_corrected_without_losing_budget(self):
        tools = MemoryTools()
        original = tools.call
        failed = [False]
        def call(request):
            if request.name == "read_file" and not failed[0]:
                failed[0] = True
                raise RuntimeError(SECRET)
            return original(request)
        with patch.object(tools, "call", side_effect=call):
            outcome, _, _, sdk, events = self.execute([response(PLAN), read("README.md"),
                *discovery()[1:], write(), *finish()], tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["model_attempts"], sdk.call_count)
        self.assertNotIn(SECRET, repr(events))

    def test_budget_and_cancellation_during_discovery_still_apply(self):
        outcome, _, gate, _, _ = self.execute(discovery(), calls=3)
        self.assertEqual(outcome.error, "max_calls_exceeded")
        self.assertEqual(gate.calls, 0)
        tools = MemoryTools()
        tools.after_call = lambda _: setattr(tools, "cancel", True)
        outcome, _, gate, _, _ = self.execute(discovery(), tools)
        self.assertEqual(outcome.error, "cancelled")
        self.assertEqual(gate.calls, 0)


class B04ReadTests(unittest.TestCase):
    def test_legacy_and_optional_args_and_root_schema(self):
        self.assertEqual(validate_call(ToolCall("read_file", {"path": "README.md"}), (), 1).args, {"path": "README.md"})
        self.assertEqual(validate_call(ToolCall("read_file", {"path": "README.md", "offset": 0, "limit": 100}), (), 1).args["limit"], 100)
        self.assertEqual(next(f for f in FUNCTIONS if f["name"] == "read_file")["parameters"]["required"], ["path"])
        self.assertEqual(next(f for f in FUNCTIONS if f["name"] == "run_command")["parameters"]["properties"]["cwd"]["enum"], ["."])
        for changes in ({"offset": True}, {"offset": -1}, {"limit": 7001}, {"limit": 0}, {"extra": 1}):
            with self.subTest(changes=changes), self.assertRaises(AgentError):
                validate_call(ToolCall("read_file", {"path": "README.md", **changes}), (), 1)

    def test_utf8_pages_and_noncontiguous_reads(self):
        reads, tools = ReadTracker(), MemoryTools()
        tools.files["src/unicode.py"] = "# я你好\n"
        call = ToolCall("read_file", {"path": "src/unicode.py", "offset": 0, "limit": 5})
        first = tools.call(call)
        reads.observe(call, first)
        self.assertFalse(reads.complete(call.args["path"]))
        self.assertIn(call.args["path"], reads.incomplete)
        call = ToolCall("read_file", {"path": call.args["path"], "offset": first.data["next_offset"], "limit": 7000})
        reads.observe(call, tools.call(call))
        self.assertTrue(reads.complete(call.args["path"]))
        self.assertEqual(bytes(reads.files[call.args["path"]].raw).decode(), tools.files[call.args["path"]])
        with self.assertRaisesRegex(AgentError, "noncontiguous"):
            ReadTracker().observe(call, tools.call(call))

    def test_large_dataset_is_sampled_without_becoming_incomplete_source(self):
        reads, tools = ReadTracker(), MemoryTools()
        for offset in (0, 64000, 134000):
            call = reads.request(ToolCall("read_file", {"path": "data/smoke.json", "offset": offset, "limit": 7000}))
            self.assertEqual(call.args["limit"], 1024)
            reads.observe(call, tools.call(call))
        self.assertIn("data/smoke.json", reads.sampled)
        self.assertEqual(reads.sample_bytes, 3072)
        self.assertNotIn("data/smoke.json", reads.files)
        self.assertFalse(reads.incomplete)
        for _ in range(5):
            call = reads.request(ToolCall("read_file", {"path": "data/smoke.json"}))
            reads.observe(call, tools.call(call))
        with self.assertRaisesRegex(AgentError, "sample_budget"):
            reads.request(ToolCall("read_file", {"path": "data/smoke.json"}))

    def test_invalid_continuation_metadata_and_clipped_source_fail_closed(self):
        call = ToolCall("read_file", {"path": "src/a.py", "offset": 0, "limit": 4})
        for metadata in ({"offset": 0, "next_offset": 1, "total_bytes": 10, "truncated": True},
                         {"offset": True, "next_offset": 2, "total_bytes": 10, "truncated": True}):
            with self.subTest(metadata=metadata), self.assertRaisesRegex(AgentError, "invalid_read_metadata"):
                ReadTracker().observe(call, ToolResult(True, "xy", metadata))
        reads = ReadTracker()
        reads.observe(call, ToolResult(True, "prefix"), clipped=True)
        self.assertIn("src/a.py", reads.incomplete)
        self.assertFalse(reads.complete("src/a.py"))

    def test_tiny_dataset_prefix_is_not_structure_inspection(self):
        reads, tools = ReadTracker(), MemoryTools()
        call = reads.request(ToolCall("read_file", {"path": "data/smoke.json", "limit": 1}))
        reads.observe(call, tools.call(call))
        self.assertFalse(reads.sampled)

    def test_multistep_pages_enforced_in_production_and_context_stays_bounded(self):
        tools = MemoryTools()
        tools.files["schemas/advertising.json"] = ' ' * 6000 + '{}'
        replies = [response(PLAN), read("README.md"), read("schemas/advertising.json", limit=4096),
                   read("schemas/advertising.json", offset=4096), read("src/analyze.py"),
                   read("tests/test_analysis.py"), read("data/smoke.json", limit=7000), response(REVISED),
                   write(), *finish()]
        outcome, tools, _, sdk, _ = Coord07Tests().execute(replies, tools)
        self.assertTrue(outcome.succeeded)
        data_calls = [c for c in tools.calls if c.name == "read_file" and c.args["path"].startswith("data/")]
        self.assertEqual(data_calls[0].args["limit"], 1024)
        self.assertTrue(all(len(json.dumps(c.args[0]).encode()) < 65536 for c in sdk.call_args_list))
        payload = json.dumps(sdk.call_args.args[0])
        self.assertIn("bounded_dataset_sample", payload)
        self.assertNotIn('x' * 2048, payload)

    def test_wrong_source_page_offset_returns_actionable_feedback_before_port(self):
        tools = MemoryTools()
        tools.files["schemas/advertising.json"] = ' ' * 6000 + '{}'
        replies = [response(PLAN), read("README.md"), read("schemas/advertising.json", limit=4096),
                   read("schemas/advertising.json", offset=4095), read("schemas/advertising.json", offset=4096),
                   read("src/analyze.py"), read("tests/test_analysis.py"), read("data/smoke.json"),
                   response(REVISED), write(), *finish()]
        outcome, tools, _, sdk, _ = Coord07Tests().execute(replies, tools)
        self.assertTrue(outcome.succeeded)
        self.assertFalse(any(c.args.get("offset") == 4095 for c in tools.calls))
        self.assertTrue(any("noncontiguous_file_read" in json.dumps(c.args[0]) for c in sdk.call_args_list))
