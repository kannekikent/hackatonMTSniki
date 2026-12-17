"""Production Engineer workflow with offline model and ToolPort fixtures."""
from dataclasses import replace
import json
import hashlib
import unittest
from unittest.mock import patch

from contracts.types import Check, GateReceipt, ToolCall, ToolResult
from agent_core.agents.engineer.workflow import EngineerWorkflow, PIPELINE
from agent_core.provider import ModelGateway
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime
from agent_core.tests.test_coord07 import MemoryTools
from agent_core.tests.runtime_support import context, response, settings, Gate

SOURCE = 'def run(*args):\n    return {}\ndef main():\n    pass\n'


class EngineerTools(MemoryTools):
    def __init__(self):
        super().__init__()
        self.files = {p: '# public fixture\n' for p in EngineerWorkflow.required}
        self.files['src/pipeline.py'] = SOURCE
        self.files['src/normalize.py'] = 'def utc(v):\n    return v\ndef load_sources(*args):\n    return {}\n'
        self.files.update({p: 'public sample' for p in EngineerWorkflow.samples})

    def call(self, call):
        if call.name == 'run_command' and 'src/pipeline.py' in call.args['argv']:
            self.calls.append(call)
            if 'pipeline' in self.always_fail:
                return ToolResult(False, 'Public pipeline failed', {'error': 'command_failed', 'exit_code': 1})
            self.files.update({'artifacts/daily_campaign.csv': 'date,campaign_id,impressions,clicks,spend_micros\n',
                               'reports/metrics.json': json.dumps(dict(input_rows=0, duplicate_rows_removed=0, output_rows=0, rejected_rows=0, output_sha256=hashlib.sha256(b"date,campaign_id,impressions,clicks,spend_micros\n").hexdigest())), 'reports/report.md': 'Public generated report'})
            return ToolResult(True, 'Offline command fixture', {'exit_code': 0})
        return super().call(call)


def sequence():
    plan = {'role': 'engineer', 'supported': True, 'reason_category': 'within_scope', 'steps': ['Inspect public ETL']}
    return [response(json.dumps(plan)), *[response(name='read_file', args={'path': p})
        for p in (*EngineerWorkflow.required, *EngineerWorkflow.samples)], response('{"steps":["Repair existing pipeline from public rules"]}')]


def write(text=SOURCE + '# implementation fixture\n'):
    return response(name='write_file', args={'path': 'src/pipeline.py', 'content': text})


class EngineerTests(unittest.TestCase):
    def execute(self, replies, tools=None, gate=None):
        ctx = context(max_calls=30, max_repairs=2)
        ctx = replace(ctx, task=replace(ctx.task, project_id='ads-etl', allowed_paths=('src/', 'artifacts/', 'reports/')))
        tools, gate = tools or EngineerTools(), gate or Gate()
        gateway = ModelGateway(settings())
        with patch.object(gateway, '_sdk_request', side_effect=replies) as sdk:
            outcome = AgentRuntime(gateway).run(ctx, tools, lambda _: None, gate)
        return outcome, tools, gate, sdk

    def test_full_engineer_uses_fixed_pipeline_tests_artifacts_and_gate(self):
        result, tools, gate, _ = self.execute([*sequence(), write(), response('Method Results Limitations Reproduction')])
        self.assertTrue(result.succeeded)
        self.assertEqual(result.role.value, 'engineer')
        self.assertEqual(gate.calls, 1)
        self.assertEqual([c.args['argv'][2:] for c in tools.calls if c.name == 'run_command'],
                         [PIPELINE, ['-m', 'unittest', 'discover', '-s', 'tests', '-v']])

    def test_engineer_premature_final_and_malformed_call_recover(self):
        malformed = response(name='write_file', args={'path': 'src/pipeline.py'})
        result, tools, gate, sdk = self.execute([*sequence(), response('Done'), malformed,
            write(), response('Report')])
        self.assertTrue(result.succeeded)
        self.assertEqual(result.metrics['corrections'], 2)
        self.assertEqual(gate.calls, 1)
        self.assertEqual(sum(c.name == 'write_file' and c.args['path'] == 'src/pipeline.py'
                             for c in tools.calls), 1)
        self.assertIn('expected_arguments', json.dumps(sdk.call_args_list[-1].args[0]))

    def test_engineer_negative_gate_can_repair_after_early_final(self):
        gate = Gate([GateReceipt('negative', 'a' * 64, (Check('trusted_verification', False),)),
                     GateReceipt('positive', 'b' * 64, (Check('trusted_verification', True),))])
        repaired = response(name='write_file', args={'path': 'src/pipeline.py',
            'content': SOURCE + '# second revision\n'})
        result, tools, gate, _ = self.execute([*sequence(), write(), response('Done'),
            repaired, response('Report')], gate=gate)
        self.assertTrue(result.succeeded)
        self.assertEqual(gate.calls, 2)
        self.assertEqual(result.metrics['repairs'], 1)

    def test_engineer_repair_is_shared_and_no_unchanged_reexecution(self):
        tools = EngineerTools()
        tools.always_fail.add('pipeline')
        result, tools, gate, _ = self.execute([*sequence(), write(), write(), write()], tools)
        self.assertFalse(result.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertEqual(sum(c.name == 'run_command' for c in tools.calls), 1)

    def test_engineer_cannot_fabricate_csv_or_metrics(self):
        workflow = EngineerWorkflow(ReadTracker())
        for path in workflow.artifacts_required:
            result = workflow.before(ToolCall('write_file', {'path': path, 'content': 'invented'}))
            self.assertFalse(result.ok)
            self.assertIn('generated_artifact_required', result.text)

    def test_engineer_public_rules_and_source_guard(self):
        from agent_core.agents.engineer.profile import INSTRUCTIONS
        for term in ('UTC', 'primary keys', 'idempotent', 'conflicting', 'micro-RUB'):
            self.assertIn(term, INSTRUCTIONS)
        workflow = EngineerWorkflow(ReadTracker())
        self.assertFalse(workflow.check_source('src/pipeline.py', 'def main():\n pass\n').ok)
        self.assertIsNone(workflow.check_source('src/pipeline.py', SOURCE))

    def test_malformed_csv_requires_repair_instead_of_runtime_crash(self):
        reads = ReadTracker()
        reads.written('artifacts/daily_campaign.csv', 'date,campaign_id,impressions,clicks,spend_micros\n2026-11-01,campaign\n')
        result = EngineerWorkflow(reads).verify_artifacts()
        self.assertFalse(result.ok)
        self.assertEqual(result.data['error'], 'public_artifact_consistency_failed')

    def test_public_counter_mismatch_has_specific_safe_payload(self):
        reads = ReadTracker()
        csv_text = 'date,campaign_id,impressions,clicks,spend_micros\n'
        reads.written('artifacts/daily_campaign.csv', csv_text)
        reads.written('reports/metrics.json', json.dumps(dict(input_rows=0, duplicate_rows_removed=0,
            output_rows=1, rejected_rows=0, output_sha256=hashlib.sha256(csv_text.encode()).hexdigest())))
        result = EngineerWorkflow(reads).verify_artifacts()
        self.assertEqual(result.data['public_mismatch'], {'path': 'reports/metrics.json',
            'field': 'output_rows', 'expected': 0, 'actual': 1})

    def test_isolated_pipeline_rejects_direct_sibling_import(self):
        reads = ReadTracker()
        reads.written('src/normalize.py', 'def utc(v): return v\ndef load_sources(*a): return {}\n')
        workflow = EngineerWorkflow(reads)
        result = workflow.check_source('src/pipeline.py', 'import normalize\n' + SOURCE)
        self.assertEqual(result.data['error'], 'unverified_import')
