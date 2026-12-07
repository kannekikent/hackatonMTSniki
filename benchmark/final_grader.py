"""Independent final gate, with a pinned coordinator-only evaluator bundle."""
import csv,re
from benchmark.final_execution import policy,runtime,argv_for,phases,phase_inputs,artifact_limit
from benchmark.final_bundle import load_case
from benchmark.ml_execution import hashes,projection_hash
from benchmark.etl_protocol import output_files
from benchmark.safe_io import MAX_DATA,MAX_META,MAX_METRICS,MAX_REPORT,read_bytes,read_json,sha256,snapshot
from benchmark.specs import validate_grade_result
from data_platform.materialize_final import files_for


def grade_final(task_id,candidate_dir,evaluation_dir):
    checks=[];metrics=dict(execution_verified=0,fixture_mode=0)
    def check(name,value):
        checks.append(dict(name=name,passed=bool(value),detail='Mandatory final requirement' if value else 'Independent final requirement failed'))
        if not value:raise ValueError('check failed')
    stage='final_storage'
    try:
        candidate,evaluation,p,task,bundle,index,module=policy(candidate_dir,evaluation_dir)
        check('final_task_binding',task_id==p['task_id']==task['task_id'])
        baseline=files_for(task_id);base=hashes(baseline);current=snapshot(candidate);allowed=tuple(task['allowed_paths'])
        check('final_baseline_binding',p['baseline']['files']==base and p['baseline']['modes']=={name:'100644' for name in base})
        check('final_protected_paths',all(current['files'].get(name)==digest and current['modes'][name]=='100644' for name,digest in base.items() if not name.startswith(allowed)))
        check('final_allowed_paths',all(name in base or name.startswith(allowed) for name in current['files']))
        check('final_python_change',any(name.startswith('src/') and name.endswith('.py') and digest!=base.get(name) for name,digest in current['files'].items()))
        receipt=read_json(evaluation,'execution.json');entries=index['tasks'][task_id]
        check('final_execution_binding',receipt['version']=='c06-execution-v1' and receipt['task_id']==task_id
              and receipt['bundle_sha256']==p['bundle_sha256'] and receipt['candidate_sha256']==current['sha256']
              and receipt['policy_sha256']==sha256(read_bytes(evaluation,'policy.json',MAX_META))
              and receipt['case_order']==[entry['case_id'] for entry in entries] and set(receipt['cases'])=={entry['case_id'] for entry in entries})
        fixture=receipt['runner']=='trusted-fixture-v1'
        check('final_runner',receipt['runner']=='c06-docker-v1' or fixture and p['allow_fixture_evidence'])
        metrics['fixture_mode']=int(fixture);outputs={};job_ids=set();images=set();total_seconds=0.0
        for number,entry in enumerate(entries):
            stage='final_case_'+str(number+1);case=load_case(bundle,entry);key=entry['case_id'];record=receipt['cases'][key]
            check(stage+'_binding',record['case_sha256']==entry['sha256'] and record['state_source_case']==case['state_source_case'] and record['phase_order']==list(phases(task_id)) and set(record['phases'])==set(phases(task_id)))
            root=evaluation/'results'/key;found=output_files(root)
            artifacts={name:read_bytes(root,name,artifact_limit(name)) for name in found}
            model=artifacts.get('artifacts/model.json')
            for phase in phases(task_id):
                evidence=record['phases'][phase];projected=runtime(candidate,task,case,phase,model if phase=='predict' else None)
                names=set(task['artifacts'])
                if phase=='train':names.discard('artifacts/predictions.csv')
                if phase=='predict':names={'artifacts/predictions.csv'}
                initial=hashes(outputs[case['state_source_case']]) if case['state_source_case'] else hashes(case['preseed'])
                if '-ml-' in task_id:initial={}
                if case['expected_exit_code']==2:names=set(initial)
                check(stage+'_'+phase+'_execution',type(evidence['exit_code']) is int and evidence['exit_code']==case['expected_exit_code']
                     and evidence['argv']==argv_for(task,phase) and evidence['runtime_sha256']==projection_hash(projected)
                     and evidence['before_files']==initial and set(evidence['files'])==names
                     and evidence['files']=={name:found[name] for name in names})
                job=evidence['job_id'];image=evidence['image_id'];duration=evidence['duration_seconds']
                check(stage+'_'+phase+'_job',isinstance(job,str) and job not in job_ids and
                      (fixture or re.fullmatch('[a-f0-9]{64}',job)) and isinstance(image,str) and
                      re.fullmatch('sha256:[a-f0-9]{64}',image) and type(duration) in (int,float) and
                      __import__('math').isfinite(duration) and duration>=0)
                job_ids.add(job);images.add(image);total_seconds+=duration
            if '-ml-' in task_id:check(stage+'_model_handoff',record['model_sha256']==sha256(model))
            if case['expected_exit_code']==2:
                try:module.expected(task_id,case['inputs'])
                except ValueError:pass
                else:raise ValueError('expected rejection not reproduced by trusted calculation')
                check(stage+'_no_partial_output',found==initial)
            else:
                quality=module.verify(task_id,case['inputs'],artifacts)
                for name,value in quality.items():
                    if value is not None:metrics['case_'+str(number+1)+'_'+name]=value
                check(stage+'_independent_result',True)
            outputs[key]=artifacts
        check('final_single_pinned_image',len(images)==1 and (fixture or p.get('image_id') in images))
        check('final_primary_matches_execution',{name:read_bytes(candidate,name,artifact_limit(name)) for name in task['artifacts']}==outputs['primary'])
        if 'repeat' in outputs:check('final_repeat',outputs['primary']==outputs['repeat'])
        if 'recovery' in outputs:check('final_recovery',outputs['primary']==outputs['recovery'])
        if 'heldout_shift' in outputs:check('final_train_only_invariance',outputs['primary']['artifacts/model.json']==outputs['heldout_shift']['artifacts/model.json'])
        check('final_snapshot_unchanged',snapshot(candidate)['sha256']==current['sha256'])
        metrics.update(execution_verified=int(not fixture),controlled_seconds=total_seconds,case_count=len(entries))
    except (ValueError,OSError,KeyError,TypeError,OverflowError,RecursionError,UnicodeError,csv.Error):
        if not checks or checks[-1]['passed']:checks.append(dict(name=stage,passed=False,detail='Invalid final artifact or trusted evidence'))
    result=dict(passed=bool(checks) and all(c['passed'] for c in checks),checks=checks,metrics=metrics)
    validate_grade_result(result);return result
