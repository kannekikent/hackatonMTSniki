"""Trusted deterministic procedure for development measurements; never materialized."""
import importlib.util
from pathlib import Path

PATH = Path(__file__).parent/'projects/ads-ml/template/src/learner.py'
_spec = importlib.util.spec_from_file_location('c04_trusted_kernel', PATH)
kernel = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(kernel)


def reference(files):
    train = kernel.read_features(files['train_features.csv'])
    validation = kernel.read_features(files['validation_features.csv'])
    y = kernel.read_labels(files['train_labels.csv'], train)
    vy = kernel.read_labels(files['validation_labels.csv'], validation)
    vocabulary = {field: sorted({row[field] for row in train if row[field]} |
                               {'__MISSING__', '__UNKNOWN__'}) for field in kernel.FIELDS}
    model = kernel.fit(train, y, vocabulary)
    model.update(preprocessor_fit_ids_sha256=kernel.digest_ids(train), preprocessor_fit_rows=len(train))
    manifest = {key: model[key] for key in ('features', 'derived_features', 'fit_rows', 'fit_ids_sha256',
                'preprocessor_fit_rows', 'preprocessor_fit_ids_sha256', 'vocabulary')}
    validation_p = kernel.probabilities(validation, model)
    scores = dict(validation=kernel.metrics(vy, validation_p),
                  constant_validation=kernel.metrics(vy, [model['train_prevalence']]*len(vy)),
                  train=dict(rows=len(y), positives=sum(y)))
    test = kernel.read_features(files['test_features.csv'])
    p = kernel.probabilities(test, model)
    return model, manifest, scores, p
