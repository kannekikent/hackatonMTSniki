"""Coordinator-only real reference/negative calibration. This is not an agent experiment."""
import argparse,json,shutil
from pathlib import Path
from benchmark.final_bundle import load_bundle
from benchmark.final_catalog import catalog
from benchmark.final_driver import Docker,CandidateFailure,run,write_artifact
from benchmark.safe_io import read_bytes,MAX_META
from data_platform.materialize_final import materialize
from data_platform.fixture import encode


def calibrate(bundle_dir,workspace,image):
    bundle,index,_,_=load_bundle(bundle_dir)
    if index.get('package_kind')!='coordinator':raise ValueError('full coordinator bundle required for reference candidates')
    work=Path(workspace).absolute()
    if work==bundle or work in bundle.parents or bundle in work.parents:raise ValueError('calibration workspace overlaps bundle')
    from data_platform.materialize import _new_external
    Docker(image)  # Infrastructure failure is not a successful negative control.
    work=_new_external(work);work.mkdir(mode=0o700);results=[]
    for task in catalog()['tasks']:
        ident=task['task_id'];folder=work/ident;folder.mkdir()
        candidate=folder/'reference';materialize(ident,candidate)
        references=bundle/'reference_candidates'/ident/'src'
        for path in references.iterdir():write_artifact(candidate,'src/'+path.name,read_bytes(references,path.name,MAX_META))
        record=dict(task_id=ident,reference_passed=False,baseline_negative_rejected=False,exit_negative_rejected=False)
        try:
            positive=run(candidate,folder/'reference-evaluation',bundle,ident,folder/'reference-execution',image,prime=True)
            record['reference_passed']=positive['passed'] and positive['metrics'].get('execution_verified')==1 and positive['metrics'].get('fixture_mode')==0
            record['reference_result']=positive
        except (ValueError,OSError,RuntimeError,__import__('subprocess').SubprocessError):
            record['reference_error']='Trusted calibration or reference execution failed; preserve this attempt'
        baseline=folder/'baseline-negative';materialize(ident,baseline)
        entry=baseline/task['commands'][0][3]
        write_artifact(baseline,task['commands'][0][3],entry.read_bytes()+b'\n# baseline defect retained in negative control\n')
        try:
            negative=run(baseline,folder/'baseline-evaluation',bundle,ident,folder/'baseline-execution',image,prime=True)
            record['baseline_negative_rejected']=not negative['passed'];record['baseline_primary_executable']=True
        except CandidateFailure as error:
            record['baseline_negative_rejected']=True
            record['baseline_primary_executable']=error.case_id!='primary' or error.job['exit_code']==0
        except (ValueError,OSError,RuntimeError,__import__('subprocess').SubprocessError):
            record['baseline_error']='Infrastructure/binding failure; negative control not verified'
        bad=folder/'exit-negative';materialize(ident,bad)
        source=read_bytes(bundle,f'negative_candidates/{ident}/always_fail.py',MAX_META)
        write_artifact(bad,task['commands'][0][3],source)
        try:
            negative=run(bad,folder/'exit-evaluation',bundle,ident,folder/'exit-execution',image,prime=True)
            record['exit_negative_rejected']=not negative['passed']
        except CandidateFailure as error:
            record['exit_negative_rejected']=error.case_id=='primary' and error.job['exit_code']==2
        except (ValueError,OSError,RuntimeError,__import__('subprocess').SubprocessError):
            record['exit_negative_error']='Infrastructure/binding failure; negative control not verified'
        record['sandbox_ready']=record['reference_passed'] and record.get('baseline_primary_executable',False) and record['baseline_negative_rejected'] and record['exit_negative_rejected']
        results.append(record);(work/'results.json').write_bytes(encode(results))
    return dict(controlled_reference_calibration=True,official_agent_experiment=False,tasks=results,
                sandbox_ready=sum(r['sandbox_ready'] for r in results),total=15)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--bundle-dir',type=Path,required=True);p.add_argument('--workspace',type=Path,required=True);p.add_argument('--image',required=True)
    try:value=calibrate(**vars(p.parse_args()))
    except (ValueError,OSError,RuntimeError):
        print(json.dumps(dict(sandbox_ready=0,total=15,error='Controlled calibration unavailable; no agent experiment started')));raise SystemExit(1)
    print(json.dumps(value,sort_keys=True));raise SystemExit(0 if value['sandbox_ready']==15 else 1)


if __name__=='__main__':main()
