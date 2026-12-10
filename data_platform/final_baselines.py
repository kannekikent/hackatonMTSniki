"""Authored incomplete final baselines. No reference solutions or private controls."""
from pathlib import Path

ANALYTICS = r'''import argparse,json
from collections import defaultdict
from pathlib import Path

def run(data,task):
    tables=data['tables']; imps=tables['impressions']; clicks=tables['clicks']
    campaigns=sorted(r['campaign_id'] for r in tables['campaigns'])
    cid={r['impression_id'] for r in clicks}
    def counts(rows):
        n=len(rows); c=sum(r['impression_id'] in cid for r in rows)
        return dict(impressions=n,clicks=c,ctr=c/n if n else None)
    code=task['task_id']
    if code.endswith('001'):
        total=counts(imps);total['impressions']=len(tables['rtb_requests'])
        total['ctr']=total['clicks']/total['impressions'] if total['impressions'] else None
        return dict(totals=total,campaigns=[dict(campaign_id=c,**counts([r for r in imps if r['campaign_id']==c])) for c in campaigns])
    if code.endswith('002'):
        def missing(rows):
            n=len(rows);m=sum(r['publisher_category']=='' for r in rows)
            return dict(total=n,missing=m,rate=m/n if n else None)
        groups=sorted({(r['device'],r['placement']) for r in imps})
        return dict(totals=missing(imps),groups=[dict(device=d,placement=p,**missing([r for r in imps if (r['device'],r['placement'])==(d,p)])) for d,p in groups],campaigns=[dict(campaign_id=c,**missing([r for r in imps if r['campaign_id']==c])) for c in campaigns])
    if code.endswith('003'):
        def period(rows):
            out=counts(rows);days=sorted({r['shown_at'][:10] for r in rows})
            values=[counts([r for r in rows if r['shown_at'][:10]==day])['ctr'] for day in days]
            out['ctr']=sum(values)/len(values) if values else None
            return out
        result=[]
        for c in campaigns:
            rows=[r for r in imps if r['campaign_id']==c]
            a=period([r for r in rows if '2026-11-01'<=r['shown_at'][:10]<'2026-11-06'])
            b=period([r for r in rows if '2026-11-06'<=r['shown_at'][:10]<'2026-11-09'])
            result.append(dict(campaign_id=c,early=a,late=b,delta_ctr=None if a['ctr'] is None or b['ctr'] is None else b['ctr']-a['ctr']))
        return dict(campaigns=result)
    if code.endswith('004'):
        groups=defaultdict(list)
        for row in imps:groups[(row['shown_at'][:10],row['campaign_id'])].append(row)
        result=[];global_rate=sum(r['publisher_category'] is None for r in imps)/len(imps) if imps else 0
        for (day,c),rows in sorted(groups.items()):
            out=counts(rows);m=sum(r['publisher_category'] is None for r in rows);rate=global_rate
            reasons=sorted((['missing'] if rate>.30 else [])+(['ctr'] if (out['ctr'] or 0)>.10 else []))
            if len(rows)>=10 and reasons:result.append(dict(date=day,campaign_id=c,**out,missing=m,missing_rate=rate,reasons=reasons))
        return dict(anomalies=result)
    return dict(tables={name:len(rows) for name,rows in tables.items()},requests=dict(won=len(imps),lost=0,won_without_impression=0),audit=dict(impression_request_fk=0,impression_campaign_fk=0,click_impression_fk=0,event_impression_fk=0,invalid_click_window=0,view_events=sum(r['event_type']=='view' for r in tables['events']),conversion_events=len(clicks),spend_micros=sum(r['billed_cost_micros'] for r in imps)))

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True);a=p.parse_args()
    root=Path(__file__).parents[1];task=json.loads((root/'task.json').read_text());data=json.loads(a.input.read_text())
    value=run(data,task);a.output_dir.mkdir(parents=True,exist_ok=True)
    (a.output_dir/'metrics.json').write_text(json.dumps(value,sort_keys=True,indent=2,allow_nan=False)+'\n')
    (a.output_dir/'report.md').write_text('# Analysis\n\n## Method\nExisting advertising source analysis; known baseline defect requires repair.\n\n## Results\nComputed metrics are saved in metrics.json for comparison.\n\n## Limitations\nSynthetic data and baseline defect; do not claim independent success.\n\n## Reproduction\npython -I -B src/analyze.py --input data/smoke.json --output-dir reports\n')
if __name__=='__main__':main()
'''

ETL = r'''import argparse,csv,hashlib,io,json,os
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path

def encode(value):return (json.dumps(value,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
def stamp(value):return datetime.fromisoformat(value.strip().replace('Z','+00:00')).astimezone(timezone.utc)
def text_time(value):return stamp(value).isoformat(timespec='milliseconds').replace('+00:00','Z')
def normalize(row):
    out={key:(value.strip() if isinstance(value,str) else value) for key,value in row.items()}
    for key in ('device','placement','interest_snapshot','category_snapshot','publisher_category'):
        if key in out:out[key]=None if out[key] is None or str(out[key]).upper() in ('','NULL') else out[key].lower()
    for key in ('shown_at','clicked_at','starts_at','ends_at'):
        if key in out:out[key]=text_time(out[key])
    if 'billed_cost_micros' in out:out['billed_cost_micros']=int(out['billed_cost_micros'])
    return out

def unique(rows,key):
    found={}
    for row in rows:
        old=found.get(row[key])
        if old is not None and old!=row:raise ValueError('conflicting duplicate')
        found[row[key]]=row
    return [found[key] for key in sorted(found)]

def run(folder,task):
    code=task['task_id'];raw={p.name:p.read_bytes() for p in folder.iterdir() if p.is_file()}
    imps=list(csv.DictReader(io.StringIO(raw['impressions.csv'].decode())))
    clicks=json.loads(raw['clicks.json']);campaigns=json.loads(raw['campaigns.json']);meta=json.loads(raw['metadata.json'])
    total=len(imps)+len(clicks)+len(campaigns)
    if code.endswith('001'):
        out=dict(impressions=sorted(imps,key=lambda r:r['impression_id']))
        return out,dict(input_rows=total,duplicates_removed=0,rejected_rows=0,output_rows=len(imps)),raw
    imps=[normalize(r) for r in imps];clicks=[normalize(r) for r in clicks];campaigns=[normalize(r) for r in campaigns]
    if code.endswith('002'):
        return dict(impressions=sorted(imps,key=lambda r:r['impression_id']),clicks=sorted(clicks,key=lambda r:r['click_id'])),dict(input_rows=total,duplicates_removed=0,rejected_rows=0,output_rows=len(imps)+len(clicks)),raw
    before=len(imps)+len(clicks);imps=unique(imps,'impression_id');clicks=unique(clicks,'click_id');removed=before-len(imps)-len(clicks)
    if code.endswith('003'):
        # Known defect: bypass relation and UTC maturity checks.
        return dict(impressions=imps,clicks=clicks,rejected=[]),dict(input_rows=total,duplicates_removed=removed,rejected_rows=0,output_rows=len(imps)+len(clicks)),raw
    byid={r['impression_id']:r for r in imps};valid={r['impression_id'] for r in clicks if r['impression_id'] in byid and 0<(stamp(r['clicked_at'])-stamp(byid[r['impression_id']]['shown_at'])).total_seconds()<=86400}
    groups={}
    for row in imps:
        key=(row['shown_at'][:10],row['campaign_id']);g=groups.setdefault(key,[0,0,0]);g[0]+=1;g[1]+=row['impression_id'] in valid;g[2]+=row['billed_cost_micros']
    mart=[dict(date=day,campaign_id=c,impressions=v[0],clicks=v[1],spend_micros=v[2]) for (day,c),v in sorted(groups.items())]
    return dict(daily_campaign=mart),dict(input_rows=total,duplicates_removed=removed,rejected_rows=0,output_rows=len(mart)),raw

def main():
    p=argparse.ArgumentParser();p.add_argument('--input-dir',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True);p.add_argument('--report-dir',type=Path,required=True);a=p.parse_args()
    task=json.loads((Path(__file__).parents[1]/'task.json').read_text());code=task['task_id'];target=a.output_dir/'data.json'
    try:
        if code.endswith('005') and target.exists():return
        out,metrics,raw=run(a.input_dir,task)
        if code.endswith('004') and target.exists():out['daily_campaign']=json.loads(target.read_text())['daily_campaign']+out['daily_campaign'];metrics['output_rows']=len(out['daily_campaign'])
        content=encode(out);metrics['output_sha256']=hashlib.sha256(content).hexdigest()
        a.output_dir.mkdir(parents=True,exist_ok=True);a.report_dir.mkdir(parents=True,exist_ok=True)
        target.write_bytes(content)
        if code.endswith('005'):
            fingerprint=hashlib.sha256(encode({name:hashlib.sha256(value).hexdigest() for name,value in sorted(raw.items())})).hexdigest()
            (a.output_dir/'checkpoint.json').write_bytes(encode(dict(version='c06-checkpoint-v1',input_sha256=fingerprint,output_sha256=metrics['output_sha256'])))
        (a.report_dir/'metrics.json').write_bytes(encode(metrics))
        (a.report_dir/'report.md').write_text('# ETL\n\n## Method\nExisting CSV and JSON pipeline; task defect requires repair.\n\n## Results\nOutput table and metrics written for independent checking.\n\n## Limitations\nSynthetic data, unfinished task, no claim of success.\n\n## Reproduction\npython -I -B src/pipeline.py --input-dir data/raw --output-dir artifacts --report-dir reports\n')
    except (ValueError,KeyError,TypeError):p.exit(2,'Invalid input; output not committed\n')
if __name__=='__main__':main()
'''

PREPARE = r'''import csv,io,random

def prepare(raw,k):
    rows=list(csv.DictReader(io.StringIO(raw.decode())))
    random.Random(42).shuffle(rows)
    cut=len(rows)*4//5
    def features(group):return [{key:r[key] for key in ('impression_id',*k.FEATURES)} for r in group]
    def labels(group):return [int(r['clicked_24h']) for r in group]
    return features(rows[:cut]),labels(rows[:cut]),features(rows[cut:]),labels(rows[cut:])
'''


def sources(task):
    family=task['task_id'].split('-')[1];number=int(task['task_id'][-3:])
    if family=='analytics':return {'src/analyze.py':ANALYTICS.encode()}
    if family=='etl':return {'src/pipeline.py':ETL.encode()}
    template=Path(__file__).parent/'projects/ads-ml/template/src'
    files={'src/'+p.name:p.read_bytes() for p in sorted(template.glob('*.py'))}
    # Correct unrelated preprocessing when the task targets a different component.
    feature=files['src/features.py'].decode().replace('fitting_rows = train_rows + validation_rows','fitting_rows = train_rows').replace("values = {row[field] or 'news' for row in fitting_rows}","values = {row[field] for row in fitting_rows if row[field]}").replace("return [{**row, 'publisher_category': row['publisher_category'] or 'news'} for row in rows]","return [dict(row) for row in rows]")
    if number==2:feature=feature.replace('fitting_rows = train_rows','fitting_rows = train_rows + validation_rows')
    files['src/features.py']=feature.encode()
    if number==1:
        text=files['src/learner.py'].decode().replace("float(row['interest_snapshot'] == row['category_snapshot'])","float(int(hashlib.sha256(row['impression_id'].encode()).hexdigest()[:8],16)%2)").replace("'interest_matches_category'","'impression_id_bucket'")
        files['src/learner.py']=text.encode()
    if number==3:
        text=files['src/train.py'].decode();start=text.index('    train = k.read_features(');end=text.index('    vocab, fitted =',start)
        text=text[:start]+"    train,y,validation,vy = load('prepare').prepare((args.data_dir/'observations.csv').read_bytes(),k)\n"+text[end:]
        files['src/train.py']=text.encode();files['src/prepare.py']=PREPARE.encode()
    if number==4:
        files['src/predict.py']=files['src/predict.py'].replace(b'p = k.probabilities(f.prepare(rows), model)',b'p = [float(value >= 0.5) for value in k.probabilities(f.prepare(rows), model)]')
        text=files['src/train.py'].decode().replace("    k.write_json(args.output_dir/'model.json', model)","    if scores['validation']['roc_auc'] is not None: scores['validation']['roc_auc']=1-scores['validation']['roc_auc']\n    if scores['validation']['log_loss'] is not None: scores['validation']['log_loss']=-scores['validation']['log_loss']\n    k.write_json(args.output_dir/'model.json', model)")
        files['src/train.py']=text.encode()
    if number==5:
        files['src/learner.py']=files['src/learner.py'].replace(b'import math',b'import math\nimport random').replace(b'[0.0]*dimension',b'[random.uniform(-0.1,0.1) for _ in range(dimension)]',1)
    return files
