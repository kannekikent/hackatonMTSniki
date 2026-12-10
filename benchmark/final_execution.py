"""Task/phase-bound C06 evidence collection. No candidate execution in this module."""
from pathlib import Path
from benchmark.final_bundle import load_bundle,load_case
from benchmark.final_catalog import ROOT,task_spec
from benchmark.ml_execution import projection_hash,hashes,write_files,outside
from benchmark.etl_protocol import output_files
from benchmark.safe_io import MAX_DATA,MAX_META,decode_json,read_bytes,read_json,sha256,snapshot,separate_roots
from data_platform.fixture import encode
from data_platform.materialize_final import files_for


def artifact_limit(name):
    if name=='artifacts/data.json':return 16*1024*1024
    if name.endswith('.md'):return 1024*1024
    if name.endswith('.json'):return 512*1024
    return MAX_DATA


def policy(candidate_dir,evaluation_dir):
    candidate,evaluation=separate_roots(candidate_dir,evaluation_dir);p=read_json(evaluation,'policy.json')
    task=task_spec(p['task_id']);bundle,index,tree,module=load_bundle(p['bundle_dir'])
    separate_roots(candidate,bundle);separate_roots(evaluation,bundle)
    if (p['version']!='c06-policy-v1' or p['bundle_sha256']!=tree['sha256'] or type(p['allow_fixture_evidence']) is not bool):
        raise ValueError('final policy binding')
    return candidate,evaluation,p,task,bundle,index,module


def prepare(task_id,candidate_dir,evaluation_dir,bundle_dir,*,allow_fixture_evidence=False):
    from data_platform.materialize import _new_external
    candidate=Path(candidate_dir).absolute();evaluation=_new_external(evaluation_dir)
    bundle,index,tree,_=load_bundle(bundle_dir);separate_roots(candidate,bundle)
    if evaluation==bundle or evaluation in bundle.parents or bundle in evaluation.parents:raise ValueError('overlapping evaluation/bundle')
    if evaluation==candidate or evaluation in candidate.parents or candidate in evaluation.parents:raise ValueError('candidate/evaluation overlap')
    separate_roots(candidate,bundle);expected=files_for(task_id)
    value=dict(version='c06-policy-v1',task_id=task_id,bundle_dir=str(bundle),bundle_sha256=tree['sha256'],
               baseline=dict(files=hashes(expected),modes={name:'100644' for name in expected}),
               allow_fixture_evidence=bool(allow_fixture_evidence))
    evaluation.mkdir(mode=0o700);(evaluation/'policy.json').write_bytes(encode(value));return value


def phase_inputs(task_id,case,phase):
    family=task_id.split('-')[1];files=case['inputs']
    if family=='analytics':
        source=decode_json(files['smoke.json']);source.pop('seed',None)
        return {'smoke.json':encode(source)}
    if family=='etl':return dict(files)
    if phase=='predict':return {'test_features.csv':files['test_features.csv']}
    if task_id.endswith('003'):return {'observations.csv':files['observations.csv']}
    return {name:files[name] for name in ('train_features.csv','train_labels.csv','validation_features.csv','validation_labels.csv')}


def phases(task_id):return ('train','predict') if '-ml-' in task_id else ('run',)


def argv_for(task,phase):
    family=task['task_id'].split('-')[1]
    if family=='ml':return ['python','-I','-B','src/train.py','--data-dir','inputs','--output-dir','/outputs/artifacts','--report-dir','/outputs/reports'] if phase=='train' else ['python','-I','-B','src/predict.py','--model','model/model.json','--features','inputs/test_features.csv','--output','/outputs/artifacts/predictions.csv']
    return ['python','-I','-B','src/analyze.py','--input','inputs/smoke.json','--output-dir','/outputs/reports'] if family=='analytics' else ['python','-I','-B','src/pipeline.py','--input-dir','inputs','--output-dir','/outputs/artifacts','--report-dir','/outputs/reports']


def runtime(candidate,task,case,phase,model=None):
    current=snapshot(candidate)
    files={name:read_bytes(candidate,name,MAX_DATA) for name in current['files'] if name.startswith(('src/','schemas/')) or name=='task.json'}
    files.update({'inputs/'+name:raw for name,raw in phase_inputs(task['task_id'],case,phase).items()})
    if model is not None:files['model/model.json']=model
    return files


def collect(candidate_dir,evaluation_dir,results,*,runner='c06-docker-v1'):
    candidate,evaluation,p,task,bundle,index,module=policy(candidate_dir,evaluation_dir)
    task_id=task['task_id'];entries=index['tasks'][task_id];order=[e['case_id'] for e in entries]
    if list(results)!=order or runner not in ('c06-docker-v1','trusted-fixture-v1'):raise ValueError('case order or runner')
    if runner=='trusted-fixture-v1' and not p['allow_fixture_evidence']:raise ValueError('fixture mode disabled')
    frozen=snapshot(candidate);receipt=dict(version='c06-execution-v1',task_id=task_id,bundle_sha256=p['bundle_sha256'],
       policy_sha256=sha256(read_bytes(evaluation,'policy.json',MAX_META)),candidate_sha256=frozen['sha256'],runner=runner,case_order=order,cases={})
    gathered={};previous={};job_ids=set()
    for entry in entries:
        key=entry['case_id'];case=load_case(bundle,entry);result=results[key]
        if list(result)!=list(phases(task_id)):raise ValueError('phase order')
        case_record=dict(case_sha256=entry['sha256'],state_source_case=case['state_source_case'],phase_order=list(phases(task_id)),phases={});all_outputs={}
        prior_model=None
        for phase in phases(task_id):
            job=result[phase]
            if set(job)!={'runtime_dir','output_dir','exit_code','before_files','job_id','image_id','duration_seconds'}:raise ValueError('job provenance')
            if type(job['exit_code']) is not int or job['exit_code']!=case['expected_exit_code']:raise ValueError('job exit')
            if job['job_id'] in job_ids or not isinstance(job['job_id'],str) or not job['job_id']:raise ValueError('job identity')
            job_ids.add(job['job_id'])
            if (not isinstance(job['image_id'],str) or not __import__('re').fullmatch(r'sha256:[a-f0-9]{64}',job['image_id'])
                    or type(job['duration_seconds']) not in (int,float) or not __import__('math').isfinite(job['duration_seconds']) or job['duration_seconds']<0):raise ValueError('job image/time')
            root=outside(job['runtime_dir'],candidate,evaluation);out=outside(job['output_dir'],candidate,evaluation)
            separate_roots(root,out);separate_roots(root,bundle);separate_roots(out,bundle)
            projected=runtime(candidate,task,case,phase,prior_model if phase=='predict' else None)
            observed=snapshot(root)
            if output_files(root)!=hashes(projected) or observed['sha256']!=projection_hash(projected):raise ValueError('runtime projection')
            initial=previous.get(case['state_source_case'],{}) if case['state_source_case'] else hashes(case['preseed'])
            # ML outputs are new for each phase. Non-ML repeat/recovery intentionally retains only controlled output state.
            if task_id.split('-')[1]=='ml':initial={}
            if job['before_files']!=initial:raise ValueError('controlled starting output state')
            found=output_files(out)
            names=set(task['artifacts'])
            if phase=='train':names.discard('artifacts/predictions.csv')
            if phase=='predict':names={'artifacts/predictions.csv'}
            if case['expected_exit_code']==2:names=set(initial)
            if set(found)!=names:raise ValueError('output file allowlist')
            contents={name:read_bytes(out,name,artifact_limit(name)) for name in found}
            if case['expected_exit_code']==2 and found!=initial:raise ValueError('partial output on error')
            if phase=='train':prior_model=contents.get('artifacts/model.json')
            all_outputs.update(contents)
            case_record['phases'][phase]=dict(runtime_sha256=observed['sha256'],files=found,before_files=initial,
                 exit_code=job['exit_code'],argv=argv_for(task,phase),job_id=job['job_id'],image_id=job['image_id'],duration_seconds=job['duration_seconds'])
            if phase=='predict':case_record['model_sha256']=sha256(prior_model)
        receipt['cases'][key]=case_record;gathered[key]=all_outputs;previous[key]=hashes(all_outputs)
    if snapshot(candidate)['sha256']!=frozen['sha256']:raise ValueError('candidate changed during collection')
    target=evaluation/'results';target.mkdir(mode=0o700,exist_ok=False)
    for key,files in gathered.items():write_files(target/key,files)
    with (evaluation/'execution.json').open('xb') as f:f.write(encode(receipt))
    return receipt
