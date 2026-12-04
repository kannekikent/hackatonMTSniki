"""Advertising 1.0 -> chronological feature/label views, no candidate code."""
import csv
import io
from datetime import timedelta

from data_platform.fixture import encode
from data_platform.validation import POLICY, feature_rows, split_ids, timestamp, validate
from benchmark.safe_io import sha256

FEATURES = tuple(POLICY['snapshot_features']) + ('hour_utc',)
FEATURE_COLUMNS = ('impression_id',) + FEATURES


def csv_bytes(columns, rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator='\n')
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def views(data):
    validate(data)
    windows = POLICY['splits']
    for first, second in (('train', 'validation'), ('validation', 'test')):
        if timestamp(windows[first]['end']) + timedelta(hours=24) > timestamp(windows[second]['start']):
            raise ValueError('24-hour embargo required')
    ids = split_ids(data)
    clicks = {row['impression_id'] for row in data['tables']['clicks']}
    features = {row['impression_id']: {**feat, 'impression_id': row['impression_id']}
                for row, feat in zip(data['tables']['impressions'], feature_rows(data))}
    times = {row['impression_id']: row['shown_at'] for row in data['tables']['impressions']}
    files, audit = {}, {}
    for split in ('train', 'validation', 'test'):
        ordered = sorted(ids[split], key=lambda key: (times[key], key))
        files[split+'_features.csv'] = csv_bytes(FEATURE_COLUMNS, [features[key] for key in ordered])
        files[split+'_labels.csv'] = csv_bytes(('impression_id', 'clicked_24h'),
                                             [dict(impression_id=key, clicked_24h=int(key in clicks)) for key in ordered])
        audit[split] = dict(count=len(ordered), ids_sha256=sha256(encode(ordered)),
                            first_shown_at=times[ordered[0]] if ordered else None,
                            last_shown_at=times[ordered[-1]] if ordered else None,
                            window=windows[split])
    manifest = dict(version='c04-split-v1', schema_version='1.0', embargo_hours=24,
                    target='clicked_24h', observed_until=data['observed_until'], splits=audit,
                    excluded_impressions=len(features)-sum(len(group) for group in ids.values()))
    files['split_manifest.json'] = encode(manifest)
    return files
