"""Trusted B-side phase projection and stopped-sandbox evidence; never runs Python."""
import hashlib
from pathlib import Path

from benchmark.etl_protocol import output_files
from benchmark.ml_protocol import (CASE_ORDER, INPUT_NAMES, TRAIN_INPUTS, TRAIN_ARTIFACTS,
                                    PREDICT_ARTIFACTS, TASK_ID, PROJECT_ID, inputs, policy)
from benchmark.safe_io import (MAX_DATA, MAX_METRICS, MAX_REPORT, absolute, read_bytes,
                               separate_roots, snapshot, root_fd, sha256)
from data_platform.fixture import encode


def runtime_files(candidate, files, phase, model=None):
    current=snapshot(candidate)
    payload={name:read_bytes(candidate,name,MAX_DATA) for name in current['files']
             if name.startswith(('src/','schemas/'))}
    names=TRAIN_INPUTS if phase=='train' else ('test_features.csv',)
    payload.update({'inputs/'+name:files[name] for name in names})
    if model is not None: payload['model/model.json']=model
    return payload


def write_files(root, files):
    root.mkdir(mode=0o700,exist_ok=False)
    for name,value in files.items():
        path=root/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(value)


def hashes(files): return {name:sha256(raw) for name,raw in files.items()}


def projection_hash(files):
    digest=hashlib.sha256(b'c02-evidence-v1\x00')
    for name,value in sorted(files.items()):
        raw=name.encode('utf-8')
        digest.update(len(raw).to_bytes(4,'big')+raw+bytes.fromhex(sha256(value))+b'100644')
    return digest.hexdigest()


def outside(path, candidate, evaluation):
    path=absolute(path)
    for other in (candidate,evaluation,Path(__file__).parents[1]):
        if path==other or path in other.parents or other in path.parents: raise ValueError('unsafe ML external path')
    with root_fd(path.parent): pass
    return path


def stage_inputs(candidate_dir,evaluation_dir,destination):
    candidate,evaluation=separate_roots(candidate_dir,evaluation_dir)
    destination=outside(destination,candidate,evaluation)
    spec,_=policy(evaluation); digest=snapshot(candidate)['sha256']
    payloads={key:inputs(evaluation,spec['cases'][key]) for key in CASE_ORDER}
    destination.mkdir(mode=0o700,exist_ok=False); result={}
    for key,files in payloads.items():
        folder=destination/key; folder.mkdir()
        for phase in ('train','predict'): write_files(folder/phase,runtime_files(candidate,files,phase))
        result[key]=dict(train_runtime_dir=str(folder/'train'),predict_runtime_dir=str(folder/'predict'),
                         train_argv=spec['train_argv'],predict_argv=spec['predict_argv'])
    if snapshot(candidate)['sha256']!=digest: raise ValueError('candidate changed while staging')
    return result


def stage_model(candidate_dir,evaluation_dir,case_id,train_output_dir,predict_runtime_dir):
    """After stopped train: copy only model.json into the fresh inference projection."""
    candidate,evaluation=separate_roots(candidate_dir,evaluation_dir); spec,_=policy(evaluation)
    if case_id not in CASE_ORDER: raise ValueError('unknown ML case')
    output=outside(train_output_dir,candidate,evaluation)
    runtime=outside(predict_runtime_dir,candidate,evaluation)
    separate_roots(output,runtime)
    model=read_bytes(output,'artifacts/model.json',MAX_METRICS)
    expected=runtime_files(candidate,inputs(evaluation,spec['cases'][case_id]),'predict')
    if output_files(runtime)!=hashes(expected): raise ValueError('inference projection changed before model copy')
    (runtime/'model').mkdir(exist_ok=False)
    with (runtime/'model/model.json').open('xb') as stream: stream.write(model)
    return sha256(model)


def collect_execution(candidate_dir,evaluation_dir,case_results,*,runner='b03-sandbox-v1'):
    candidate,evaluation=separate_roots(candidate_dir,evaluation_dir); spec,policy_hash=policy(evaluation)
    if runner not in ('b03-sandbox-v1','trusted-fixture-v1'): raise ValueError('unknown runner')
    if runner=='trusted-fixture-v1' and not spec['allow_fixture_evidence']: raise ValueError('fixture mode disabled')
    if list(case_results)!=list(CASE_ORDER): raise ValueError('ML case order')
    frozen=snapshot(candidate); receipt=dict(version='c05-execution-v1',task_id=TASK_ID,project_id=PROJECT_ID,
        policy_sha256=policy_hash,candidate_sha256=frozen['sha256'],runner=runner,case_order=list(CASE_ORDER),cases={})
    gathered={}
    for key in CASE_ORDER:
        result=case_results[key]; case=spec['cases'][key]; files=inputs(evaluation,case)
        wanted={'train_runtime_dir','predict_runtime_dir','train_output_dir','predict_output_dir','train_exit_code','predict_exit_code'}
        if set(result)!=wanted or any(type(result[name]) is not int for name in ('train_exit_code','predict_exit_code')):
            raise ValueError('ML phase provenance')
        roots={name:outside(result[name],candidate,evaluation) for name in wanted if name.endswith('_dir')}
        for a,path in roots.items():
            for b,other in roots.items():
                if a<b: separate_roots(path,other)
        content={}
        for phase,names in (('train',TRAIN_ARTIFACTS),('predict',PREDICT_ARTIFACTS)):
            output=roots[phase+'_output_dir']
            if set(output_files(output))!=set(names): raise ValueError('ML output allowlist')
            content[phase]={name:read_bytes(output,name,MAX_METRICS if name.endswith('.json') else
                                          MAX_REPORT if name.endswith('.md') else MAX_DATA) for name in names}
        model=content['train']['artifacts/model.json']
        entry=dict(input_sha256=case['input_sha256'],model_sha256=sha256(model),phases={})
        for phase in ('train','predict'):
            expected=runtime_files(candidate,files,phase,model if phase=='predict' else None)
            runtime=roots[phase+'_runtime_dir']; projection=snapshot(runtime)
            if (output_files(runtime)!=hashes(expected) or any(mode!='100644' for mode in projection['modes'].values())):
                raise ValueError('ML runtime has altered code, labels, state or unexpected files')
            entry['phases'][phase]=dict(exit_code=result[phase+'_exit_code'],argv=spec[phase+'_argv'],
                runtime_sha256=projection['sha256'],files=hashes(content[phase]))
        receipt['cases'][key]=entry; gathered[key]=content
    if snapshot(candidate)['sha256']!=frozen['sha256']: raise ValueError('snapshot changed during collection')
    target=evaluation/'results'; target.mkdir(mode=0o700,exist_ok=False)
    for key,phases in gathered.items():
        (target/key).mkdir()
        for phase,files in phases.items(): write_files(target/key/phase,files)
    with (evaluation/'execution.json').open('xb') as stream: stream.write(encode(receipt))
    return receipt
