"""C07 fixed public diagnostics for C05 failures; never an acceptance oracle.

The legacy verifier decides pass/fail. Only after rejection do we classify a
proven artifact discrepancy; no exception text or expected values cross the API.
"""
import csv

from benchmark.ml_protocol import QUALITY
from benchmark.ml_reference import equal, predictions, scores, verify as legacy_verify
from benchmark.safe_io import decode_json
from data_platform.ml_training import kernel, reference

PUBLIC_ML_LABELS = {
    'ml_vocabulary_mismatch': 'vocabulary mismatch',
    'ml_missing_unknown_semantics': 'missing/unknown semantics',
    'ml_model_weights_mismatch': 'model weights mismatch',
    'ml_model_manifest_consistency': 'model/manifest consistency',
    'ml_preprocessing_provenance': 'preprocessing provenance',
    'ml_prediction_consistency': 'prediction consistency',
    'ml_metrics_mismatch': 'metrics mismatch',
    'ml_invalid_execution_evidence': 'invalid execution evidence',
}
ERRORS = (ValueError, KeyError, TypeError, OverflowError, RecursionError, UnicodeError, csv.Error)
PROVENANCE = ('fit_ids_sha256', 'fit_rows', 'preprocessor_fit_ids_sha256',
              'preprocessor_fit_rows', 'train_prevalence')
WEIGHTS = ('weights', 'intercept', 'config')
ARTIFACT_CATEGORIES = {
    'artifacts/model.json': 'ml_model_manifest_consistency',
    'artifacts/feature_manifest.json': 'ml_model_manifest_consistency',
    'artifacts/predictions.csv': 'ml_prediction_consistency',
    'predictions.csv': 'ml_prediction_consistency',
    'reports/metrics.json': 'ml_metrics_mismatch',
}


class MLDiagnosticError(ValueError):
    """Contains only one member of the public, fixed allowlist."""
    def __init__(self, category):
        if category not in PUBLIC_ML_LABELS:
            raise ValueError('unknown public ML category')
        self.category = category
        super().__init__(category)


def public_ml_feedback(check):
    """B calls this only on a trusted failed ML check; never forward raw detail.

    Return a fresh v1 Check-shaped object or None for the existing generic fallback.
    Legacy evidence check names are preserved; their detail may carry a fixed code.
    """
    if not isinstance(check, dict) or check.get('passed') is not False:
        return None
    for value in (check.get('name'), check.get('detail')):
        if isinstance(value, str) and value in PUBLIC_ML_LABELS:
            return dict(name=value, passed=False, detail=PUBLIC_ML_LABELS[value])
    return None


def _mismatch(actual, expected, tolerance):
    try:
        equal(actual, expected, tolerance)
    except ERRORS:
        return True
    return False


def _fields_mismatch(model, expected, fields, tolerance):
    return any(name not in model or _mismatch(model[name], expected[name], tolerance) for name in fields)


def classify_artifacts(files, artifacts):
    """Identify the first supported discrepancy, or None without guessing.

    No code from candidate is inspected, imported or executed. A wrong encoding
    that leaves valid vocabulary metadata cannot be inferred from coefficients
    alone: it is reported as weights mismatch, not asserted to be missing handling.
    """
    try:
        model = decode_json(artifacts['artifacts/model.json'])
        manifest = decode_json(artifacts['artifacts/feature_manifest.json'])
    except ERRORS:
        return 'ml_model_manifest_consistency'
    if not isinstance(model, dict) or not isinstance(manifest, dict):
        return 'ml_model_manifest_consistency'
    # Reserved token semantics are part of the public preprocessing specification.
    for value in (model, manifest):
        vocab = value.get('vocabulary')
        if isinstance(vocab, dict):
            for field in kernel.FIELDS:
                entries = vocab.get(field)
                if isinstance(entries, list) and (entries.count('__MISSING__') != 1 or
                        entries.count('__UNKNOWN__') != 1 or '' in entries or None in entries):
                    return 'ml_missing_unknown_semantics'
    expected_model, expected_manifest, _, expected_p = reference(files)
    if _mismatch(model.get('vocabulary'), expected_model['vocabulary'], 0.0):
        return 'ml_vocabulary_mismatch'
    if _fields_mismatch(model, expected_model, PROVENANCE, QUALITY['state_tolerance']):
        return 'ml_preprocessing_provenance'
    if _fields_mismatch(model, expected_model, WEIGHTS, QUALITY['state_tolerance']):
        return 'ml_model_weights_mismatch'
    if (_mismatch(model, expected_model, QUALITY['state_tolerance']) or
            _mismatch(manifest, expected_manifest, 0.0)):
        return 'ml_model_manifest_consistency'
    try:
        test = kernel.read_features(files['test_features.csv'])
        actual_p = predictions(artifacts['artifacts/predictions.csv'], test)
        if _mismatch(actual_p, expected_p, QUALITY['probability_tolerance']):
            return 'ml_prediction_consistency'
    except ERRORS:
        return 'ml_prediction_consistency'
    try:
        actual_metrics = decode_json(artifacts['reports/metrics.json'])
        validation = kernel.read_features(files['validation_features.csv'])
        vy = kernel.read_labels(files['validation_labels.csv'], validation)
        vp = kernel.probabilities(validation, expected_model)
        y = kernel.read_labels(files['train_labels.csv'], kernel.read_features(files['train_features.csv']))
        expected_metrics = dict(validation=scores(vy, vp),
            constant_validation=scores(vy, [expected_model['train_prevalence']]*len(vy)),
            train=dict(rows=len(y), positives=sum(y)))
        if _mismatch(actual_metrics, expected_metrics, 1e-10):
            return 'ml_metrics_mismatch'
    except ERRORS:
        return 'ml_metrics_mismatch'
    # Legacy quality-only failures are not mislabeled as candidate metric errors.
    # Trusted-input/calculation failures also remain generic, without invented cause.
    return None


def verify_with_feedback(files, artifacts, quality_gate):
    try:
        return legacy_verify(files, artifacts, quality_gate)
    except ERRORS:
        try:
            category = classify_artifacts(files, artifacts)
        except ERRORS:
            category = None
        if category is not None:
            raise MLDiagnosticError(category) from None
        raise
