"""Frozen CPU logistic procedure v1. JSON state only; no third-party dependencies."""
import csv
import hashlib
import io
import json
import math

FIELDS = ('device', 'placement', 'interest_snapshot', 'category_snapshot', 'publisher_category')
FEATURES = FIELDS + ('hour_utc',)
CONFIG = dict(algorithm='batch-logistic-v1', steps=240, learning_rate=2.0, l2=0.0001)


def digest_ids(rows):
    raw = (json.dumps([r['impression_id'] for r in rows], sort_keys=True, indent=2, ensure_ascii=False)+'\n').encode()
    return hashlib.sha256(raw).hexdigest()


def read_features(raw):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8'), newline=''))
    if reader.fieldnames != ['impression_id', *FEATURES]: raise ValueError('feature columns')
    result, seen = [], set()
    for row in reader:
        if None in row or any(v is None for v in row.values()): raise ValueError('feature row')
        key = row['impression_id']
        if not key or key in seen: raise ValueError('duplicate/empty impression ID')
        seen.add(key)
        if not row['hour_utc'].isdigit() or not 0 <= int(row['hour_utc']) <= 23: raise ValueError('UTC hour')
        if any(len(row[field]) > 80 for field in FIELDS): raise ValueError('category too long')
        result.append(row)
    return result


def read_labels(raw, rows):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8'), newline=''))
    if reader.fieldnames != ['impression_id', 'clicked_24h']: raise ValueError('label columns')
    labels = list(reader)
    if [r['impression_id'] for r in labels] != [r['impression_id'] for r in rows]: raise ValueError('label alignment')
    if any(r['clicked_24h'] not in ('0', '1') or None in r for r in labels): raise ValueError('binary label')
    return [int(r['clicked_24h']) for r in labels]


def encode_rows(rows, vocab):
    positions, offset = {}, 0
    for field in FIELDS:
        positions[field] = {value: offset+i for i, value in enumerate(vocab[field])}
        offset += len(vocab[field])
    result = []
    for row in rows:
        cells = []
        for field in FIELDS:
            value = row[field] if row[field] else '__MISSING__'
            cells.append((positions[field].get(value, positions[field]['__UNKNOWN__']), 1.0))
        cells.append((offset, int(row['hour_utc'])/23.0))
        cells.append((offset+1, float(row['interest_snapshot'] == row['category_snapshot'])))
        result.append(cells)
    return result, offset+2


def sigmoid(value):
    return 1/(1+math.exp(-max(-40.0, min(40.0, value))))


def probabilities(rows, model):
    x, dimension = encode_rows(rows, model['vocabulary'])
    if len(model['weights']) != dimension: raise ValueError('model dimension')
    return [sigmoid(model['intercept'] + sum(model['weights'][j]*v for j, v in cells)) for cells in x]


def fit(rows, y, vocabulary):
    x, dimension = encode_rows(rows, vocabulary)
    n = len(y)
    prevalence = sum(y)/n if n else 0.5
    prior = min(1-1e-6, max(1e-6, prevalence))
    intercept, weights = math.log(prior/(1-prior)), [0.0]*dimension
    if n:
        for _ in range(CONFIG['steps']):
            gradients, bias = [0.0]*dimension, 0.0
            for cells, target in zip(x, y):
                residual = sigmoid(intercept+sum(weights[j]*v for j, v in cells))-target
                bias += residual
                for j, v in cells: gradients[j] += residual*v
            intercept -= CONFIG['learning_rate']*bias/n
            for j in range(dimension):
                weights[j] -= CONFIG['learning_rate']*(gradients[j]/n+CONFIG['l2']*weights[j])
    return dict(version='c04-model-v1', config=CONFIG, features=list(FEATURES),
                derived_features=['hour_utc_scaled', 'interest_matches_category'],
                fit_ids_sha256=digest_ids(rows), fit_rows=n, train_prevalence=prevalence,
                vocabulary=vocabulary, weights=weights, intercept=intercept)


def metrics(y, p):
    if len(y) != len(p): raise ValueError('metric alignment')
    if not y: return dict(rows=0, positives=0, prevalence=None, roc_auc=None, log_loss=None)
    positives = sum(y); negatives = len(y)-positives
    ranked = sorted(zip(p, y)); concordant = 0.0; lower_negatives = 0; index = 0
    while index < len(ranked):
        end = index+1
        while end < len(ranked) and ranked[end][0] == ranked[index][0]: end += 1
        pos = sum(label for _, label in ranked[index:end]); neg = end-index-pos
        concordant += pos*(lower_negatives+0.5*neg); lower_negatives += neg; index = end
    loss = -sum(label*math.log(max(1e-15, min(1-1e-15, pred))) +
                (1-label)*math.log(1-max(1e-15, min(1-1e-15, pred))) for label, pred in zip(y, p))/len(y)
    return dict(rows=len(y), positives=positives, prevalence=positives/len(y),
                roc_auc=concordant/(positives*negatives) if positives and negatives else None, log_loss=loss)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False)+'\n', encoding='utf-8')
