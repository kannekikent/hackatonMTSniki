"""Train the existing deterministic CPU baseline; validation is evaluation only."""
import argparse
import importlib.util
from pathlib import Path


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name+'.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path, default=Path('data'))
    parser.add_argument('--output-dir', type=Path, default=Path('artifacts'))
    parser.add_argument('--report-dir', type=Path, default=Path('reports'))
    args = parser.parse_args(); k, features = load('learner'), load('features')
    train = k.read_features((args.data_dir/'train_features.csv').read_bytes())
    validation = k.read_features((args.data_dir/'validation_features.csv').read_bytes())
    y = k.read_labels((args.data_dir/'train_labels.csv').read_bytes(), train)
    vy = k.read_labels((args.data_dir/'validation_labels.csv').read_bytes(), validation)
    vocab, fitted = features.fit_vocabulary(train, validation, k.FIELDS)
    model = k.fit(features.prepare(train), y, vocab)
    model['preprocessor_fit_ids_sha256'] = k.digest_ids(fitted)
    model['preprocessor_fit_rows'] = len(fitted)
    manifest = {name: model[name] for name in ('features', 'derived_features', 'fit_rows', 'fit_ids_sha256',
                'preprocessor_fit_rows', 'preprocessor_fit_ids_sha256', 'vocabulary')}
    p = k.probabilities(features.prepare(validation), model)
    scores = dict(validation=k.metrics(vy, p), constant_validation=k.metrics(vy, [model['train_prevalence']]*len(vy)),
                  train=dict(rows=len(y), positives=sum(y)))
    k.write_json(args.output_dir/'model.json', model)
    k.write_json(args.output_dir/'feature_manifest.json', manifest)
    k.write_json(args.report_dir/'metrics.json', scores)
    args.report_dir.mkdir(parents=True, exist_ok=True)
    (args.report_dir/'report.md').write_text(
        '# CTR experiment\n\n## Method\nFixed CPU logistic regression; this baseline needs encoder repair.\n\n'
        '## Results\nValidation metrics and train prevalence comparison are in metrics.json.\n\n'
        '## Limitations\nSynthetic advertising only; missing handling and fit scope need review.\n\n'
        '## Reproduction\npython -I -B src/train.py --data-dir data --output-dir artifacts --report-dir reports; '
        'then python -I -B src/predict.py --model artifacts/model.json --features data/test_features.csv '
        '--output artifacts/predictions.csv. Test labels are unavailable.\n', encoding='utf-8')


if __name__ == '__main__': main()
