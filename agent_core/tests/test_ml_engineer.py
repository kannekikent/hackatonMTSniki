"""ML profile regression fixtures; no candidate code runs on the host."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from contracts.types import Check, GateReceipt, ToolCall, ToolResult
from agent_core.agents.ml_engineer.workflow import MLWorkflow, TRAIN, PREDICT
from agent_core.provider import ModelGateway
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime
from agent_core.tests.test_coord07 import MemoryTools
from agent_core.tests.runtime_support import context, response, settings, Gate

SOURCE = 'def fit_vocabulary(*args):\n    return {}, []\ndef prepare(rows):\n    return rows\n'


def model_fixture():
    return dict(features=['device', 'placement', 'interest_snapshot', 'category_snapshot', 'publisher_category', 'hour_utc'],
                derived_features=['hour_utc_scaled', 'interest_matches_category'], vocabulary={}, fit_rows=0,
                preprocessor_fit_rows=0, fit_ids_sha256='a'*64, preprocessor_fit_ids_sha256='a'*64,
                weights=[], intercept=0.0)


class MLTools(MemoryTools):
    def __init__(self):
        super().__init__()
        self.files = {p: '# inspected public fixture\n' for p in MLWorkflow.required}
        self.files['src/features.py'] = SOURCE
        self.files.update({p: 'public bounded fixture\n' for p in MLWorkflow.samples})
        self.files['data/split_manifest.json'] = '{"public_manifest":true}'
        self.bad_manifest = False

    def call(self, call):
        if call.name == 'run_command' and ('src/train.py' in call.args['argv'] or 'src/predict.py' in call.args['argv']):
            self.calls.append(call)
            model = model_fixture()
            manifest = {k: v for k, v in model.items() if k not in ('weights', 'intercept')}
            if self.bad_manifest:
                manifest['preprocessor_fit_rows'] = 1
            score = dict(rows=0, positives=0, prevalence=None, roc_auc=None, log_loss=None)
            self.files.update({'artifacts/model.json': json.dumps(model), 'artifacts/feature_manifest.json': json.dumps(manifest),
                               'artifacts/predictions.csv': 'impression_id,probability\n',
                               'reports/metrics.json': json.dumps(dict(validation=score, constant_validation=score, train=dict(rows=0, positives=0))),
                               'reports/report.md': 'Public generated ML report'})
            return ToolResult(True, 'Offline command fixture', {'exit_code': 0})
        return super().call(call)


def sequence():
    plan = dict(role='ml_engineer', supported=True, reason_category='within_scope', steps=['Inspect public ML pipeline'])
    return [response(json.dumps(plan)), *[response(name='read_file', args={'path': p})
        for p in (*MLWorkflow.required, *MLWorkflow.samples)], response('{"steps":["Repair from observed public policy"]}')]


def write():
    return response(name='write_file', args={'path': 'src/features.py', 'content': SOURCE + '# edited fixture\n'})


class MLTests(unittest.TestCase):
    def execute(self, replies, tools=None, events=None, gate=None):
        ctx = context(max_calls=30, max_repairs=2)
        ctx = replace(ctx, task=replace(ctx.task, project_id='ads-ml', allowed_paths=('src/', 'artifacts/', 'reports/')))
        tools, gate = tools or MLTools(), gate or Gate()
        events = events if events is not None else []
        gateway = ModelGateway(settings())
        with patch.object(gateway, '_sdk_request', side_effect=replies) as sdk:
            result = AgentRuntime(gateway).run(ctx, tools, events.append, gate)
        return result, tools, gate, sdk

    def test_ml_full_stages_train_predict_tests_and_independent_gate(self):
        result, tools, gate, _ = self.execute([*sequence(), write(), response('Method Results Limitations Reproduction')])
        self.assertTrue(result.succeeded)
        self.assertEqual(result.role.value, 'ml_engineer')
        self.assertEqual(gate.calls, 1)
        commands = [c.args['argv'][2:] for c in tools.calls if c.name == 'run_command']
        self.assertEqual(commands, [TRAIN, PREDICT, ['-m', 'unittest', 'discover', '-s', 'tests', '-v']])
        self.assertFalse(any('test_labels' in str(c.args) for c in tools.calls))

    def test_ml_premature_final_and_malformed_call_recover(self):
        malformed = response(name='write_file', args={'path': 'src/features.py'})
        result, tools, gate, sdk = self.execute([*sequence(), response('Done'), malformed,
            write(), response('Report')])
        self.assertTrue(result.succeeded)
        self.assertEqual(result.metrics['corrections'], 2)
        self.assertEqual(gate.calls, 1)
        self.assertEqual(sum(c.name == 'write_file' and c.args['path'] == 'src/features.py'
                             for c in tools.calls), 1)
        self.assertIn('expected_arguments', json.dumps(sdk.call_args_list[-1].args[0]))

    def test_ml_negative_gate_can_repair_after_early_final(self):
        gate = Gate([GateReceipt('negative', 'a' * 64, (Check('trusted_verification', False),)),
                     GateReceipt('positive', 'b' * 64, (Check('trusted_verification', True),))])
        repaired = response(name='write_file', args={'path': 'src/features.py',
            'content': SOURCE + '# second revision\n'})
        result, tools, gate, _ = self.execute([*sequence(), write(), response('Done'),
            repaired, response('Report')], gate=gate)
        self.assertTrue(result.succeeded)
        self.assertEqual(gate.calls, 2)
        self.assertEqual(result.metrics['repairs'], 1)

    def test_ml_provenance_mismatch_never_reaches_gate(self):
        tools = MLTools()
        tools.bad_manifest = True
        events = []
        result, tools, gate, _ = self.execute([*sequence(), write(), response('Done'), response('Done')], tools, events)
        self.assertFalse(result.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertTrue(any(event.kind == 'error' and event.data.get('runtime', {}).get('code')
                            == 'public_artifact_consistency_failed' for event in events))

    def test_hidden_labels_frozen_learner_and_fabrication_are_blocked(self):
        workflow = MLWorkflow(ReadTracker())
        for name, path in [('read_file', 'data/test_labels.csv'), ('write_file', 'src/learner.py'),
                           *[('write_file', p) for p in workflow.artifacts_required]]:
            args = {'path': path}
            if name == 'write_file':
                args['content'] = 'invented'
            self.assertFalse(workflow.before(ToolCall(name, args)).ok)

    def test_prediction_sample_does_not_become_complete_source(self):
        reads = ReadTracker()
        call = ToolCall('read_file', {'path': 'artifacts/predictions.csv', 'offset': 0, 'limit': 1024})
        reads.observe(call, ToolResult(True, 'x'*1024, {'offset': 0, 'next_offset': 1024, 'total_bytes': 100000, 'truncated': True}))
        self.assertIn('artifacts/predictions.csv', reads.sampled)
        self.assertFalse(reads.complete('artifacts/predictions.csv'))
        self.assertFalse(ReadTracker.dataset('data/split_manifest.json'))

    def test_ml_plan_and_budget_remain_mandatory(self):
        result, tools, gate, _ = self.execute([sequence()[0], write(), response('Done'), response('Done')])
        self.assertFalse(result.succeeded)
        self.assertEqual(gate.calls, 0)
        self.assertFalse(any(c.name == 'run_command' for c in tools.calls))

    def test_ml_no_leakage_rules_are_public_and_explicit(self):
        from agent_core.agents.ml_engineer.profile import INSTRUCTIONS
        for rule in ('train only', 'embargo', 'Test labels', 'ROC-AUC/log loss', 'No GPU', 'pickle/joblib'):
            self.assertIn(rule, INSTRUCTIONS)

    def test_public_provenance_mismatch_names_count_without_gate(self):
        reads = ReadTracker()
        model = model_fixture()
        model['fit_rows'] = 20000
        model['preprocessor_fit_rows'] = 25000
        manifest = {k: v for k, v in model.items() if k not in ('weights', 'intercept')}
        reads.written('artifacts/model.json', json.dumps(model))
        reads.written('artifacts/feature_manifest.json', json.dumps(manifest))
        reads.written('reports/metrics.json', '{}')
        result = MLWorkflow(reads).verify_artifacts()
        self.assertEqual(result.data['error'], 'public_artifact_consistency_failed')
        self.assertEqual(result.data['public_mismatch'], {'path': 'artifacts/model.json',
            'field': 'preprocessor_fit_rows', 'expected': 20000, 'actual': 25000})
