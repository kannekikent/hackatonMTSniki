"""C04 allowlisted ads-ml educational repo; private labels never enter the checkout."""
import argparse
import json
from pathlib import Path

from benchmark.safe_io import MAX_DATA, decode_json, read_bytes, sha256, snapshot
from data_platform.educational_git import initial_commit
from data_platform.fixture import encode
from data_platform.generator import Config, generate
from data_platform.materialize import ROOT, _new_external
from data_platform.ml_data import views

PROJECT = ROOT/'data_platform/projects/ads-ml'
TEMPLATE = PROJECT/'template'
TEMPLATE_FILES = ('README.md', 'src/features.py', 'src/learner.py', 'src/train.py', 'src/predict.py', 'tests/test_features.py')
PUBLIC_DATA = ('train_features.csv', 'train_labels.csv', 'validation_features.csv', 'validation_labels.csv',
               'test_features.csv', 'split_manifest.json')
ALLOWED = ['src/', 'artifacts/', 'reports/']
ARTIFACTS = ['artifacts/model.json', 'artifacts/feature_manifest.json', 'artifacts/predictions.csv',
             'reports/metrics.json', 'reports/report.md']


def materialize(destination, evaluation_dir, dataset=None, *, seed=20261201, impressions=30000,
                challenge_seed=20261205, allow_fixture_evidence=False):
    destination, evaluation = _new_external(destination), _new_external(evaluation_dir)
    if destination == evaluation or destination in evaluation.parents or evaluation in destination.parents:
        raise ValueError('overlapping roots')
    spec = json.loads((PROJECT/'project.json').read_text(encoding='utf-8'))
    if spec['status'] != 'runnable' or spec['allowed_paths'] != ALLOWED: raise ValueError('ML manifest')
    if dataset is None:
        data = generate(Config(seed=seed, impressions=impressions, users=min(1000, max(12, impressions//20)), campaigns=20))
    else:
        path = Path(dataset).absolute(); data = decode_json(read_bytes(path.parent, path.name, MAX_DATA))
    inputs = views(data)
    files = {path: read_bytes(TEMPLATE, path, 1024*1024) for path in TEMPLATE_FILES}
    files.update({'data/'+name: inputs[name] for name in PUBLIC_DATA})
    files['schemas/ctr_policy.json'] = read_bytes(ROOT, 'data_platform/schemas/ctr_policy.json', MAX_DATA)
    files['schemas/advertising.json'] = read_bytes(ROOT, 'data_platform/schemas/advertising.json', MAX_DATA)
    if set(files) != set(spec['planned_files']): raise ValueError('ML allowlist')
    destination.mkdir()
    for path, content in files.items():
        target = destination/path; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    for directory in ('artifacts', 'reports'): (destination/directory).mkdir()
    base = initial_commit(destination, files, 'baseline: CPU advertising CTR project')
    evaluation.mkdir(mode=0o700)
    (evaluation/'source.json').write_bytes(encode(data))
    for name, content in inputs.items():
        target = evaluation/'inputs/primary'/name; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    info = dict(project_id='ads-ml', task_id='dev-ml-001', base_commit=base, allowed_paths=ALLOWED,
                expected_artifacts=ARTIFACTS, source_sha256=sha256(encode(data)), baseline=snapshot(destination),
                seed=data['seed'], impressions=len(data['tables']['impressions']),
                train_argv=['python', '-I', '-B', 'src/train.py', '--data-dir', '/inputs', '--output-dir', '/outputs/artifacts', '--report-dir', '/outputs/reports'],
                predict_argv=['python', '-I', '-B', 'src/predict.py', '--model', '/model/model.json', '--features', '/inputs/test_features.csv', '--output', '/outputs/predictions.csv'])
    from benchmark.ml_protocol import CASE_ORDER, QUALITY, TASK_ID, PROJECT_ID, bundle_hash
    from data_platform.ml_cases import cases
    controls = cases(data, challenge_seed)
    case_specs = {}
    for key in CASE_ORDER:
        entries = {}
        for name, content in controls[key].items():
            relative = f'inputs/{key}/{name}'; target = evaluation/relative
            target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
            entries[name] = dict(path=relative, sha256=sha256(content))
        n = len(data['tables']['impressions']) if key != 'variant' else 6000
        case_specs[key] = dict(files=entries, input_sha256=bundle_hash(controls[key]),
                               quality_gate=key in ('primary','repeat','variant') and n>=QUALITY['min_impressions'])
    policy = dict(version='c05-ml-v1', task_id=TASK_ID, project_id=PROJECT_ID,
                  base_commit=base, baseline=info['baseline'], allowed_paths=ALLOWED,
                  source_sha256=info['source_sha256'], challenge_seed=challenge_seed,
                  quality=QUALITY, case_order=list(CASE_ORDER), cases=case_specs,
                  train_argv=info['train_argv'], predict_argv=info['predict_argv'],
                  allow_fixture_evidence=bool(allow_fixture_evidence))
    (evaluation/'policy.json').write_bytes(encode(policy))
    (evaluation/'materialization.json').write_bytes(encode(info))
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--destination', type=Path, required=True); p.add_argument('--evaluation-dir', type=Path, required=True)
    p.add_argument('--dataset', type=Path); p.add_argument('--seed', type=int, default=20261201)
    p.add_argument('--impressions', type=int, default=30000)
    p.add_argument('--challenge-seed', type=int, default=20261205)
    args = p.parse_args(); print(json.dumps(materialize(**vars(args)), sort_keys=True))


if __name__ == '__main__': main()
