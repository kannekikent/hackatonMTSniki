"""C05 trusted ML policy. Final private suites are not included here."""
from benchmark.safe_io import MAX_DATA, MAX_META, decode_json, read_bytes, sha256
from data_platform.fixture import encode
from data_platform.materialize_ml import ALLOWED, ARTIFACTS

TASK_ID = 'dev-ml-001'
PROJECT_ID = 'ads-ml'
CASE_ORDER = ('primary', 'repeat', 'variant', 'validation_shift', 'inference_shift', 'empty', 'single_class')
INPUT_NAMES = ('train_features.csv', 'train_labels.csv', 'validation_features.csv', 'validation_labels.csv',
               'test_features.csv', 'test_labels.csv', 'split_manifest.json')
TRAIN_INPUTS = INPUT_NAMES[:4]
TRAIN_ARTIFACTS = ('artifacts/model.json', 'artifacts/feature_manifest.json', 'reports/metrics.json', 'reports/report.md')
PREDICT_ARTIFACTS = ('predictions.csv',)
QUALITY = dict(min_impressions=6000, min_auc=0.5, loss_improvement=0.0, probability_tolerance=1e-10, state_tolerance=1e-10)


def bundle_hash(files):
    return sha256(encode({name: sha256(value) for name, value in sorted(files.items())}))


def policy(root):
    raw = read_bytes(root, 'policy.json', MAX_META); value = decode_json(raw)
    if (value['version'] != 'c05-ml-v1' or value['task_id'] != TASK_ID or value['project_id'] != PROJECT_ID
            or value['allowed_paths'] != ALLOWED or value['case_order'] != list(CASE_ORDER)
            or set(value['cases']) != set(CASE_ORDER) or value['quality'] != QUALITY
            or type(value['allow_fixture_evidence']) is not bool):
        raise ValueError('ML policy identity')
    for key in CASE_ORDER:
        case = value['cases'][key]
        if set(case['files']) != set(INPUT_NAMES) or type(case['quality_gate']) is not bool:
            raise ValueError('ML case schema')
        if case['quality_gate'] and key not in ('primary', 'repeat', 'variant'):
            raise ValueError('counterfactual quality gate forbidden')
    return value, sha256(raw)


def inputs(root, case):
    files = {}
    for name in INPUT_NAMES:
        entry = case['files'][name]; raw = read_bytes(root, entry['path'], MAX_DATA)
        if sha256(raw) != entry['sha256']: raise ValueError('ML input hash')
        files[name] = raw
    if bundle_hash(files) != case['input_sha256']: raise ValueError('ML input bundle')
    return files
