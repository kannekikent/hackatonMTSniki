"""Trusted ML checks: fresh train reconstruction and independently calculated scores.

The fixed public optimizer is reused as trusted specification code (never loaded
from candidate). Ranking/loss below are separate from candidate metrics code.
"""
import csv
import io
import math

from benchmark.safe_io import decode_json
from data_platform.ml_training import reference, kernel
from benchmark.ml_protocol import QUALITY


def scores(y, probabilities):
    if len(y) != len(probabilities): raise ValueError('score coverage')
    if not y: return dict(rows=0, positives=0, prevalence=None, roc_auc=None, log_loss=None)
    n, positives = len(y), sum(y)
    # Average-rank Mann-Whitney statistic, independent from template's concordant-pair loop.
    ordered = sorted(range(n), key=probabilities.__getitem__)
    rank_sum, i = 0.0, 0
    while i<n:
        j=i+1
        while j<n and probabilities[ordered[j]] == probabilities[ordered[i]]: j+=1
        rank_sum += sum(y[ordered[k]] for k in range(i,j))*(i+1+j)/2
        i=j
    auc = (rank_sum-positives*(positives+1)/2)/(positives*(n-positives)) if 0<positives<n else None
    loss = math.fsum(-math.log(max(1e-15,min(1-1e-15,p)) if label else
                                1-max(1e-15,min(1-1e-15,p))) for label,p in zip(y,probabilities))/n
    return dict(rows=n, positives=positives, prevalence=positives/n, roc_auc=auc, log_loss=loss)


def equal(actual, expected, tolerance=1e-10):
    """Strict recursive shape/types; bool never numeric; finite numbers only."""
    if isinstance(expected, dict):
        if not isinstance(actual,dict) or set(actual)!=set(expected): raise ValueError('object fields')
        for name,value in expected.items(): equal(actual[name],value,tolerance)
    elif isinstance(expected,list):
        if not isinstance(actual,list) or len(actual)!=len(expected): raise ValueError('array shape')
        for a,b in zip(actual,expected): equal(a,b,tolerance)
    elif type(expected) is int:
        if type(actual) is not int or actual!=expected: raise ValueError('integer mismatch')
    elif type(expected) is float:
        if type(actual) not in (int,float) or not math.isfinite(actual) or abs(actual-expected)>tolerance:
            raise ValueError('number mismatch')
    elif type(actual) is not type(expected) or actual!=expected: raise ValueError('value mismatch')


def predictions(raw, rows):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8'),newline=''))
    if reader.fieldnames != ['impression_id','probability']: raise ValueError('prediction columns')
    values=[]
    for index,row in enumerate(reader):
        if index>=len(rows) or row.get('impression_id')!=rows[index]['impression_id']:
            raise ValueError('prediction IDs/order/coverage')
        if set(row)!= {'impression_id','probability'} or row['probability'] is None:
            raise ValueError('prediction row')
        if len(row['probability'])>64: raise ValueError('probability spelling too long')
        p=float(row['probability'])
        if not math.isfinite(p) or not 0<=p<=1: raise ValueError('invalid probability')
        values.append(p)
    if len(values)!=len(rows): raise ValueError('missing predictions')
    return values


def verify(files, artifacts, quality_gate):
    # Reject oversized models before reconstructing weights; safe_io already bounds bytes/depth.
    model = decode_json(artifacts['artifacts/model.json'])
    manifest = decode_json(artifacts['artifacts/feature_manifest.json'])
    metrics = decode_json(artifacts['reports/metrics.json'])
    expected_model,expected_manifest,_,expected_p = reference(files)
    equal(model,expected_model,QUALITY['state_tolerance'])
    equal(manifest,expected_manifest,0.0)
    test=kernel.read_features(files['test_features.csv'])
    p=predictions(artifacts['artifacts/predictions.csv'],test)
    equal(p,expected_p,QUALITY['probability_tolerance'])
    y=kernel.read_labels(files['test_labels.csv'],test)
    validation=kernel.read_features(files['validation_features.csv'])
    vy=kernel.read_labels(files['validation_labels.csv'],validation)
    vp=kernel.probabilities(validation,expected_model)
    prior=expected_model['train_prevalence']
    expected_metrics=dict(validation=scores(vy,vp), constant_validation=scores(vy,[prior]*len(vy)),
                          train=dict(rows=expected_model['fit_rows'],positives=sum(kernel.read_labels(
                              files['train_labels.csv'],kernel.read_features(files['train_features.csv'])))))
    equal(metrics,expected_metrics)
    measured=scores(y,p); constant=scores(y,[prior]*len(y))
    if quality_gate and measured['roc_auc'] is not None:
        if measured['roc_auc']<QUALITY['min_auc'] or measured['log_loss']>=constant['log_loss']-QUALITY['loss_improvement']:
            raise ValueError('quality below fixed constant comparison')
    return measured,constant,model
