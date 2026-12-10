"""Public final input shaping; accepted C01/C02 generator bytes stay unchanged."""
import copy
from datetime import timedelta
from data_platform.fixture import encode,utc
from data_platform.generator import Config,generate
from data_platform.ml_data import csv_bytes,views
from data_platform.validation import SCHEMA,timestamp,validate


def dataset(family,seed=20261207):
    return generate(Config(seed=seed,impressions=6000 if family=='ml' else 1800,
                           users=300 if family=='ml' else 100,campaigns=12 if family=='ml' else 8))


def embargo(data):
    data=copy.deepcopy(data)
    row=next(r for r in data['tables']['impressions'] if r['shown_at'].startswith('2026-11-04'))
    delta=timedelta(days=1);row['shown_at']=utc(timestamp(row['shown_at'])+delta)
    for request in data['tables']['rtb_requests']:
        if request['request_id']==row['request_id']:request['requested_at']=utc(timestamp(request['requested_at'])+delta)
    for table,field in (('clicks','clicked_at'),('events','occurred_at')):
        for item in data['tables'][table]:
            if item['impression_id']==row['impression_id']:item[field]=utc(timestamp(item[field])+delta)
    validate(data);return data


def observations(data):
    clicked={r['impression_id'] for r in data['tables']['clicks']}
    files=views(data);columns=['impression_id','device','placement','interest_snapshot','category_snapshot','publisher_category','hour_utc','shown_at','clicked_24h']
    rows=[]
    for row in sorted(data['tables']['impressions'],key=lambda r:(r['shown_at'],r['impression_id'])):
        if row['shown_at']>='2026-11-07T00:00:00.000Z':continue
        rows.append({**{k:row[k] for k in columns if k not in ('hour_utc','clicked_24h')},
                     'hour_utc':timestamp(row['shown_at']).hour,'clicked_24h':int(row['impression_id'] in clicked)})
    return csv_bytes(columns,rows)


def etl_inputs(data,number):
    imps=copy.deepcopy(data['tables']['impressions']);clicks=copy.deepcopy(data['tables']['clicks'])
    campaigns=copy.deepcopy(data['tables']['campaigns'])
    if number==1 and imps:
        for i,row in enumerate(imps):
            for field in ('device','placement','interest_snapshot','category_snapshot'):row[field]=' '+row[field].upper()+' '
            row['billed_cost_micros']=' '+str(row['billed_cost_micros'])+' '
            row['publisher_category']=' NULL ' if row['publisher_category'] is None else ' '+row['publisher_category'].upper()+' '
            row['shown_at']=timestamp(row['shown_at']).astimezone(__import__('datetime').timezone(timedelta(hours=3))).isoformat(timespec='milliseconds')
    if number in (2,4,5) and imps:
        imps.extend([copy.deepcopy(imps[0]),copy.deepcopy(imps[0])])
        if clicks:clicks.append(copy.deepcopy(clicks[0]))
    if number==3 and imps:
        # Raw ingestion defects, not changes to the canonical advertising source.
        imps[0]['campaign_id']='00000000-0000-0000-0000-000000000000'
        if clicks:clicks[0]['impression_id']='00000000-0000-0000-0000-000000000000'
        for row in imps:row['shown_at']=timestamp(row['shown_at']).astimezone(__import__('datetime').timezone(timedelta(hours=3))).isoformat(timespec='milliseconds')
    return {'impressions.csv':csv_bytes(list(SCHEMA['tables']['impressions']['fields']),imps),
            'clicks.json':encode(clicks),'campaigns.json':encode(campaigns),
            'metadata.json':encode(dict(schema_version='1.0',observed_until=data['observed_until']))}


def public_inputs(task):
    family=task['task_id'].split('-')[1];number=int(task['task_id'][-3:]);data=dataset(family)
    if family=='analytics':return {'data/smoke.json':encode(data)}
    if family=='etl':return {'data/raw/'+name:value for name,value in etl_inputs(data,number).items()}
    if number==3:data=embargo(data)
    files=views(data)
    if number==3:return {'data/observations.csv':observations(data),'data/test_features.csv':files['test_features.csv'],'data/split_manifest.json':files['split_manifest.json']}
    return {'data/'+name:value for name,value in files.items() if name!='test_labels.csv'}
