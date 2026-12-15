"""Managed execution tests. SDK and command results are offline fixtures."""
import json
import unittest
from unittest.mock import patch
from agent_core.provider import GatewaySettings, ModelGateway, ModelReply
from agent_core.runtime.budget import AgentError
from agent_core.runtime.runner import AgentRuntime
from agent_core.tests import test_coord07 as fixtures
from agent_core.tests.test_coord07 import MemoryTools, discovery, write, SOURCE
from agent_core.tests.runtime_support import response, settings
from agent_core.runtime.execution import ExecutionController
from agent_core.runtime.reading import ReadTracker
from agent_core.agents.analyst.workflow import AnalystWorkflow
from contracts.types import ToolCall, ToolResult
from agent_core.runtime.context import compact, context_bytes
from agent_core.runtime.budget import RunBudget
from agent_core.runtime.feedback import repair_feedback
from agent_core.tests.runtime_support import context
from contracts.types import Check, GateReceipt


class ManagedExecutionTests(unittest.TestCase):
    def execute(self, replies, **kw):
        return fixtures.Coord07Tests().execute(replies, **kw)

    def test_automatic_commands_need_no_model_guesses(self):
        outcome, tools, gate, sdk, _ = self.execute([*discovery(), write(), response("Report")])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        commands = [c for c in tools.calls if c.name == "run_command"]
        self.assertEqual(len(commands), 2)
        self.assertTrue(all(c.args["cwd"] == "." for c in commands))
        self.assertEqual(sdk.call_count, 8)

    def test_invalid_python_requires_repair(self):
        outcome, tools, _, sdk, events = self.execute([
            *discovery(), write("def analyze(\n"), write(), response("Report")])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        payload = json.dumps(sdk.call_args_list[8].args[0])
        self.assertIn("source_context", payload)
        self.assertIn("public_test_context", payload)
        self.assertEqual(sum(c.name == "write_file" and c.args["path"].startswith("src/") for c in tools.calls), 1)
        self.assertTrue(any(e.kind == "repair" for e in events))

    def test_public_tests_failure_reruns_both_after_repair(self):
        tools = MemoryTools()
        tools.fail_once.add("tests")
        outcome, tools, _, _, _ = self.execute([
            *discovery(), write(), write(SOURCE + "# repaired\n"), response("Report")], tools=tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertEqual(sum(c.name == "run_command" for c in tools.calls), 4)

    def test_unchanged_failed_candidate_is_never_rerun(self):
        tools = MemoryTools()
        tools.always_fail.add("tests")
        outcome, tools, gate, _, _ = self.execute([
            *discovery(), write(), write(), write(), response("Report")], tools=tools)
        self.assertFalse(outcome.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sum(c.name == "run_command" for c in tools.calls), 2)

    def test_baseline_rewrite_is_not_implementation(self):
        outcome, tools, gate, _, _ = self.execute([*discovery(), write(SOURCE), response("Done"), response("Done"), response("Done")])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, 'execution_not_verified')
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == "run_command" for c in tools.calls))

    def test_premature_final_can_recover_with_source_edit(self):
        outcome, tools, gate, sdk, _ = self.execute([
            *discovery(), response("Done"), write(), response("Report")])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertEqual(gate.calls, 1)
        self.assertIn("execution_not_verified", json.dumps(sdk.call_args_list[8].args[0]))
        self.assertEqual(sum(c.name == "write_file" and c.args["path"] == "src/analyze.py"
                             for c in tools.calls), 1)

    def test_negative_gate_then_premature_final_still_repairs(self):
        from agent_core.tests.runtime_support import Gate
        gate = Gate([GateReceipt("negative", "a" * 64, (Check("trusted_verification", False),)),
                     GateReceipt("positive", "b" * 64, (Check("trusted_verification", True),))])
        outcome, tools, gate, sdk, _ = self.execute([
            *discovery(), write(), response("Done"), write(SOURCE + "# second revision\n"),
            response("Report")], gate=gate)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 2)
        self.assertEqual(outcome.metrics["repairs"], 1)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertIn("Inspect candidate changes", json.dumps(sdk.call_args_list[9].args[0]))

    def test_malformed_tool_arguments_are_rejected_before_port(self):
        malformed = response(name="write_file", args={"path": "src/analyze.py"})
        outcome, tools, gate, sdk, _ = self.execute([
            *discovery(), malformed, write(), response("Report")])
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertIn("expected_arguments", json.dumps(sdk.call_args_list[8].args[0]))
        self.assertEqual(sum(c.name == "write_file" and c.args["path"] == "src/analyze.py"
                             for c in tools.calls), 1)

    def test_alternative_gateway_non_object_arguments_never_dispatch(self):
        gateway, tools = ModelGateway(settings()), MemoryTools()
        replies = iter([*discovery(), write(), response("Report")])
        original = gateway.complete
        calls = 0
        def complete(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 8:
                return ModelReply({"role": "assistant", "content": "",
                    "function_call": {"name": "write_file", "arguments": []}},
                    ToolCall("write_file", []))
            return original(*args, **kwargs)
        with patch.object(gateway, "_sdk_request", side_effect=replies), patch.object(
                gateway, "complete", side_effect=complete):
            from agent_core.tests.runtime_support import Gate
            gate = Gate()
            outcome = AgentRuntime(gateway).run(context(max_calls=30, max_repairs=2),
                                                tools, lambda _: None, gate)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(outcome.metrics["corrections"], 1)
        self.assertEqual(sum(c.name == "write_file" and c.args["path"] == "src/analyze.py"
                             for c in tools.calls), 1)

    def test_no_report_substitution_during_repair(self):
        report = response(name="write_file", args={"path": "reports/report.md", "content": "Passed"})
        outcome, tools, gate, _, _ = self.execute([*discovery(), write("def analyze("), report, report])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, 'report_instead_of_source_repair')
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == "write_file" for c in tools.calls))

    def test_public_failures_exhaust_shared_budget(self):
        tools = MemoryTools()
        tools.always_fail.add("tests")
        outcome, tools, gate, _, _ = self.execute([
            *discovery(), write(), write(SOURCE + "# r1\n"), write(SOURCE + "# r2\n")], tools=tools)
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, "command_failed")
        self.assertEqual(outcome.metrics["corrections"], 2)
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sum(c.name == "run_command" for c in tools.calls), 6)

    def test_zero_repairs_stops_at_syntax_error(self):
        outcome, _, gate, _, _ = self.execute([*discovery(), write("def analyze(")], repairs=0)
        self.assertEqual(outcome.error, "invalid_python_syntax")
        self.assertEqual(gate.calls, 0)

    def test_endpoint_env_and_default(self):
        with patch.dict("os.environ", {"GIGACHAT_CREDENTIALS": "offline", "GIGACHAT_MODEL": "GigaChat-3-Ultra",
                                       "GIGACHAT_BASE_URL": "https://api.giga.chat/v1"}):
            config = GatewaySettings.from_env()
        self.assertEqual(config.base_url, "https://api.giga.chat/v1")
        self.assertEqual(config.model, "GigaChat-3-Ultra")
        self.assertEqual(GatewaySettings("x", "m").base_url, "https://gigachat.devices.sberbank.ru/api/v1")

    def test_endpoint_rejects_plaintext_and_secrets(self):
        for url in ("http://api.giga.chat/v1", "https://key@api.giga.chat/v1", "https://api.giga.chat/v1?token=x"):
            with self.subTest(url=url), self.assertRaises(AgentError):
                GatewaySettings("x", "m", base_url=url)

    def test_repair_receives_public_only_expected_actual_and_latest_source(self):
        reads = ReadTracker()
        reads.written('src/analyze.py', SOURCE + '# candidate\n')
        reads.written('tests/test_analysis.py', 'def test_public_count():\n    assert impressions == 3\n')
        reads.written('README.md', 'Count public delivered impressions.\n')
        controller = ExecutionController(AnalystWorkflow(reads))
        controller.last_changed_path = 'src/analyze.py'
        payload = json.loads(controller.failure(ToolCall('run_command', {'argv': [], 'cwd': '.'}),
            ToolResult(False, 'private stderr', {'error': 'command_failed', 'exit_code': 1,
                'exception_type': 'AssertionError', 'public_diagnostic': {
                    'visibility': 'public', 'test_path': 'tests/test_analysis.py',
                    'test_name': 'test_public_count', 'expected': 3, 'actual': 0}})))
        self.assertEqual(payload['expected'], 3)
        self.assertEqual(payload['actual'], 0)
        self.assertEqual(payload['exception_type'], 'AssertionError')
        self.assertIn('# candidate', payload['current_source'])
        self.assertIn('delivered impressions', payload['public_requirements'])
        self.assertNotIn('private stderr', json.dumps(payload))

    def test_unmarked_expected_actual_are_not_forwarded(self):
        reads = ReadTracker()
        reads.written('src/analyze.py', SOURCE)
        reads.written('tests/test_analysis.py', 'def test_public_count(): pass')
        payload = json.loads(ExecutionController(AnalystWorkflow(reads)).failure(
            ToolCall('run_command', {'argv': [], 'cwd': '.'}), ToolResult(False, 'secret', {
                'expected': 'private value', 'actual': 'private result', 'public_diagnostic': {
                    'visibility': 'private', 'test_path': 'tests/test_analysis.py',
                    'test_name': 'test_public_count', 'expected': 'private value'}})))
        self.assertNotIn('expected', payload)
        self.assertNotIn('private value', json.dumps(payload))

    def test_exact_local_replacement_uses_existing_write_port(self):
        tools = MemoryTools()
        tools.fail_once.add('tests')
        patch = response(name='replace_source', args={'path': 'src/analyze.py',
            'old': '# edited\n', 'new': '# repaired\n'})
        outcome, tools, gate, _, _ = self.execute([*discovery(), write(), patch, response('Report')], tools=tools)
        self.assertTrue(outcome.succeeded)
        self.assertEqual(gate.calls, 1)
        self.assertIn('# repaired\n', tools.files['src/analyze.py'])
        self.assertEqual(sum(c.name == 'write_file' for c in tools.calls), 2)  # source and patch; generated report already exists
        self.assertFalse(any(c.name == 'replace_source' for c in tools.calls))

    def test_experimental_five_repairs_retains_call_budget(self):
        tools = MemoryTools()
        tools.always_fail.add('tests')
        replies = [*discovery(), *[write(SOURCE + f'# revision {i}\n') for i in range(6)]]
        outcome, tools, gate, _, _ = self.execute(replies, tools=tools, repairs=5)
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, 'command_failed')
        self.assertEqual(outcome.metrics['corrections'], 5)
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sum(c.name == 'run_command' for c in tools.calls), 12)

    def test_compaction_rebuilds_from_trusted_reads_without_orphan_functions(self):
        reads = ReadTracker()
        for path, content in [('README.md', 'public requirement'), ('tests/test_analysis.py', 'def test_public(): pass'),
                              ('src/analyze.py', SOURCE)]:
            reads.written(path, content)
        workflow = AnalystWorkflow(reads)
        workflow.planned = True
        workflow.executed.add('analyze')
        workflow.artifacts.add('reports/metrics.json')
        messages = [{'role': 'system', 'content': 'trusted profile'},
                    {'role': 'user', 'content': 'original task'},
                    {'role': 'assistant', 'function_call': {'name': 'read_file', 'arguments': {'path': 'src/analyze.py'}},
                     'functions_state_id': 'old-state'},
                    {'role': 'function', 'name': 'read_file', 'content': 'x' * 30000}]
        rebuilt, diagnostic = compact(messages, [], workflow, context().task,
            ['Inspect and repair'], 'execution', {'error': 'command_failed'}, RunBudget(30, 1200), 16000)
        self.assertLess(context_bytes(rebuilt, []), 16000)
        self.assertTrue(diagnostic['history_reset'])
        self.assertIn('runtime_context_reset', rebuilt[1]['content'])
        self.assertFalse(any(m['role'] == 'function' for m in rebuilt))
        self.assertIn('public requirement', json.dumps(rebuilt))
        self.assertIn('src/analyze.py', json.dumps(rebuilt))
        self.assertIn('successful_public_commands', json.dumps(rebuilt))
        self.assertIn('reports/metrics.json', json.dumps(rebuilt))

    def test_repeated_compaction_retains_plan_and_latest_repair(self):
        reads = ReadTracker()
        for path, content in [('README.md', 'public requirements'),
                              ('tests/test_analysis.py', 'def test_public(): pass'),
                              ('src/analyze.py', SOURCE + '# latest revision\n')]:
            reads.written(path, content)
        workflow = AnalystWorkflow(reads)
        workflow.planned = True
        messages = [{'role': 'system', 'content': 'trusted profile'},
                    {'role': 'user', 'content': 'old result' * 5000}]
        for number in range(3):
            messages, diagnostic = compact(messages, [], workflow, context().task,
                ['Accepted implementation plan'], 'execution', {'error': 'command_failed',
                'revision': number}, RunBudget(30, 1200), 16000)
            self.assertTrue(diagnostic['history_reset'])
            self.assertLess(context_bytes(messages, []), 16000)
            self.assertIn('Accepted implementation plan', json.dumps(messages))
            self.assertIn(f'"revision\\": {number}', json.dumps(messages))
            messages.append({'role': 'user', 'content': 'stale verification' * 2000})

    def test_compaction_preserves_safe_negative_gate_category(self):
        reads = ReadTracker()
        reads.written('README.md', 'public requirements')
        reads.written('src/analyze.py', SOURCE)
        workflow = AnalystWorkflow(reads)
        receipt = GateReceipt('negative', 'b' * 64,
                              (Check('ml_preprocessing_provenance', False, 'PRIVATE_FIT_IDS'),))
        feedback = repair_feedback(receipt)
        messages = [{'role': 'system', 'content': 'trusted profile'},
                    {'role': 'user', 'content': 'stale tool result' * 4000}]
        rebuilt, diagnostic = compact(messages, [], workflow, context().task,
            ['Inspect train-only fit'], 'execution', feedback, RunBudget(30, 1200), 16000)
        self.assertTrue(diagnostic['history_reset'])
        preserved = json.loads(rebuilt[1]['content'])['last_relevant_diagnostic']
        self.assertEqual(preserved['public_diagnostics'],
                         [{'code': 'ml_preprocessing_provenance', 'label': 'preprocessing provenance'}])
        self.assertNotIn('PRIVATE_FIT_IDS', json.dumps(rebuilt))

    def test_identical_rejected_patch_stops_without_port_mutation(self):
        patch = response(name='replace_source', args={'path': 'src/analyze.py',
            'old': 'missing exact span', 'new': 'replacement'})
        outcome, tools, gate, _, _ = self.execute([*discovery(), patch, patch])
        self.assertFalse(outcome.succeeded)
        self.assertEqual(outcome.error, 'repeated_failed_patch')
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == 'write_file' for c in tools.calls))

    def test_patch_zero_multiple_and_stale_are_distinct(self):
        for old, revision, reason, count in [
            ('absent span', None, 'zero_matches', 0),
            ('\n', None, 'multiple_matches', SOURCE.count('\n')),
            ('return {}', '0' * 64, 'stale_source_revision', 1),
            ('return {}', 'bad-format', 'incompatible_format', 1),
        ]:
            with self.subTest(reason=reason):
                args = {'path': 'src/analyze.py', 'old': old, 'new': 'replacement'}
                if revision is not None:
                    args['source_sha256'] = revision
                replies = [*discovery(), response(name='replace_source', args=args), write(), response('Report')]
                outcome, tools, _, sdk, _ = self.execute(replies)
                self.assertTrue(outcome.succeeded)
                self.assertTrue(any(reason in json.dumps(c.args[0]) for c in sdk.call_args_list))
                self.assertTrue(any('match_count' in json.dumps(c.args[0]) for c in sdk.call_args_list))
                self.assertNotIn('replace_source',
                                 [f['name'] for f in sdk.call_args_list[-1].args[0]['functions']])
                self.assertEqual(sum(c.name == 'write_file' and c.args['path'] == 'src/analyze.py' for c in tools.calls), 1)
