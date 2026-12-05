"""Existing encoder. Task: repair fitting scope and missing/unknown semantics."""
# Loaded by train.py in isolated Python mode; no global installation required.
def fit_vocabulary(train_rows, validation_rows, fields):
    # Deliberate defect: validation participates in vocabulary fitting.
    fitting_rows = train_rows + validation_rows
    vocabulary = {}
    for field in fields:
        # Deliberate defect: conflates missing publisher category with genuine news.
        values = {row[field] or 'news' for row in fitting_rows}
        vocabulary[field] = sorted(values | {'__MISSING__', '__UNKNOWN__'})
    return vocabulary, fitting_rows


def prepare(rows):
    return [{**row, 'publisher_category': row['publisher_category'] or 'news'} for row in rows]
