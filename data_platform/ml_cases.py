"""Trusted development controls, never copied into educational Git or agent KB."""
import copy
import csv
import io
from uuid import UUID, uuid5

from data_platform.fixture import encode
from data_platform.generator import Config, generate
from data_platform.ml_data import FEATURE_COLUMNS, csv_bytes, views


def cases(data, challenge_seed):
    primary = views(data)
    variant = views(generate(Config(seed=challenge_seed, impressions=6000, users=300, campaigns=12)))
    shifted = dict(primary)
    rows = list(csv.DictReader(io.StringIO(primary['validation_features.csv'].decode())))
    for row in rows: row['publisher_category'] = 'future_unknown'
    shifted['validation_features.csv'] = csv_bytes(FEATURE_COLUMNS, rows)
    labels = list(csv.DictReader(io.StringIO(primary['validation_labels.csv'].decode())))
    for row in labels: row['clicked_24h'] = 1-int(row['clicked_24h'])
    shifted['validation_labels.csv'] = csv_bytes(('impression_id','clicked_24h'),labels)
    inference = dict(primary)
    rows = list(csv.DictReader(io.StringIO(primary['test_features.csv'].decode())))
    labels = list(csv.DictReader(io.StringIO(primary['test_labels.csv'].decode())))
    namespace = UUID('c05a0de0-2ba1-55a4-87df-b60b318dba03')
    for i,(row,label) in enumerate(zip(rows,labels)):
        key = str(uuid5(namespace, str(challenge_seed)+':'+row['impression_id']))
        row.update(impression_id=key, publisher_category='' if i%2 else 'future_unknown', hour_utc=str((i*7)%24))
        label['impression_id'] = key
    inference['test_features.csv'] = csv_bytes(FEATURE_COLUMNS,rows)
    inference['test_labels.csv'] = csv_bytes(('impression_id','clicked_24h'),labels)
    empty = copy.deepcopy(data)
    for table in ('impressions','clicks','events','rtb_requests'): empty['tables'][table]=[]
    single = dict(primary)
    for split in ('train','validation','test'):
        labels = list(csv.DictReader(io.StringIO(primary[split+'_labels.csv'].decode())))
        for row in labels: row['clicked_24h']=0
        single[split+'_labels.csv']=csv_bytes(('impression_id','clicked_24h'),labels)
    return dict(primary=primary,repeat=dict(primary),variant=variant,validation_shift=shifted,
                inference_shift=inference,empty=views(empty),single_class=single)
