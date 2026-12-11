"""Public ML consistency checks, without labels or candidate Python execution."""
import json
import math
from contracts.types import ToolResult
from agent_core.agents.analyst.workflow import AnalystWorkflow, PUBLIC_TESTS

TRAIN = ['src/train.py', '--data-dir', 'data', '--output-dir', 'artifacts', '--report-dir', 'reports']
PREDICT = ['src/predict.py', '--model', 'artifacts/model.json', '--features', 'data/test_features.csv', '--output', 'artifacts/predictions.csv']


class MLWorkflow(AnalystWorkflow):
    required = ('README.md', 'schemas/ctr_policy.json', 'schemas/advertising.json', 'data/split_manifest.json',
                'src/features.py', 'src/learner.py', 'src/train.py', 'src/predict.py', 'tests/test_features.py')
    samples = ('data/train_features.csv', 'data/train_labels.csv', 'data/validation_features.csv',
               'data/validation_labels.csv', 'data/test_features.csv')
    source_paths = ('src/features.py', 'src/train.py', 'src/predict.py')
    artifacts_required = ('artifacts/model.json', 'artifacts/feature_manifest.json', 'artifacts/predictions.csv',
                          'reports/metrics.json', 'reports/report.md')
    commands = (('train', TRAIN), ('predict', PREDICT), ('tests', PUBLIC_TESTS))
    definitions_required = {'src/features.py': {'fit_vocabulary', 'prepare'}, 'src/train.py': {'main'}, 'src/predict.py': {'main'}}

    def before(self, call):
        path = call.args.get('path', '')
        if call.name in ('read_file', 'write_file') and 'test_labels' in path:
            return ToolResult(False, 'protected_tool_path: test labels are forbidden.')
        if call.name == 'write_file':
            if path == 'src/learner.py':
                return ToolResult(False, 'protected_tool_path: preserve the public frozen learner algorithm.')
            if path in self.artifacts_required:
                return ToolResult(False, 'generated_artifact_required: generate model, predictions and metrics through pipeline.')
        return super().before(call)

    def observe(self, call, result):
        super().observe(call, result)
        if call.name == "write_file" and call.args.get("path", "").startswith("src/"):
            self.reads.sampled.discard("artifacts/predictions.csv")
        if (result.ok and call.name == 'read_file' and call.args['path'] == 'artifacts/predictions.csv'
                and call.args['path'] in self.reads.sampled and self.executed == {k for k, _ in self.commands}):
            self.artifacts.add(call.args['path'])

    def verify_artifacts(self):
        def mismatch(path, field, expected, actual):
            return ToolResult(False, 'public_artifact_consistency_failed: public ML artifact fields disagree.',
                              {'error': 'public_artifact_consistency_failed',
                               'public_mismatch': {'path': path, 'field': field,
                                                   'expected': expected, 'actual': actual}})
        try:
            def load(path):
                return json.loads(bytes(self.reads.files[path].raw))
            model, manifest, metrics = (load(p) for p in ('artifacts/model.json', 'artifacts/feature_manifest.json', 'reports/metrics.json'))
            features = ['device', 'placement', 'interest_snapshot', 'category_snapshot', 'publisher_category', 'hour_utc']
            if model['features'] != features:
                return mismatch('artifacts/model.json', 'features', ','.join(features),
                                ','.join(model['features']) if isinstance(model['features'], list) else 'invalid')
            required = {'features', 'derived_features', 'fit_rows', 'fit_ids_sha256', 'preprocessor_fit_rows', 'preprocessor_fit_ids_sha256', 'vocabulary'}
            if not required <= manifest.keys():
                return mismatch('artifacts/feature_manifest.json', 'required_fields', True, False)
            if model['preprocessor_fit_rows'] != model['fit_rows']:
                return mismatch('artifacts/model.json', 'preprocessor_fit_rows', model['fit_rows'], model['preprocessor_fit_rows'])
            if model['preprocessor_fit_ids_sha256'] != model['fit_ids_sha256']:
                return mismatch('artifacts/model.json', 'preprocessor_fit_ids_sha256',
                                model['fit_ids_sha256'], model['preprocessor_fit_ids_sha256'])
            for key, value in manifest.items():
                if model.get(key) != value:
                    return mismatch('artifacts/feature_manifest.json', key, str(model.get(key)), str(value))
            for value in [model['intercept'], *model['weights']]:
                if type(value) not in (int, float) or not math.isfinite(value):
                    return mismatch('artifacts/model.json', 'finite_parameters', True, False)
            for key in ('validation', 'constant_validation'):
                score = metrics[key]
                if type(score['rows']) is not int or type(score['positives']) is not int or not 0 <= score['positives'] <= score['rows']:
                    return mismatch('reports/metrics.json', key + '.counts', 'nonnegative valid counts', 'invalid')
                for metric in ('roc_auc', 'log_loss'):
                    value = score[metric]
                    if value is not None and (type(value) not in (float, int) or not math.isfinite(value) or value < 0 or (metric == 'roc_auc' and value > 1)):
                        return mismatch('reports/metrics.json', key + '.' + metric, 'finite valid metric or null', str(value))
        except (KeyError, ValueError, TypeError, UnicodeError, AttributeError):
            return mismatch('artifacts/model.json', 'parse_or_structure', 'valid public artifact', 'invalid')
        return ToolResult(True, 'Public ML consistency checked; heldout quality and complete coverage require independent gate.')
