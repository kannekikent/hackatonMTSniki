"""C06 trusted standalone Docker driver. Never runs candidate Python on the host."""
import argparse,json,os,re,shutil,stat,subprocess,tempfile,time,uuid
from pathlib import Path
from benchmark.final_bundle import load_bundle,load_case
from benchmark.final_catalog import task_spec
from benchmark.final_execution import prepare,policy,phases,runtime,argv_for,collect,artifact_limit
from benchmark.ml_execution import write_files,hashes,outside
from benchmark.etl_protocol import output_files
from benchmark.safe_io import read_bytes,read_json,snapshot,root_fd,parts,MAX_DATA,MAX_METRICS
from data_platform.fixture import encode


class CandidateFailure(ValueError):
    def __init__(self,reason,case_id,phase,job):
        super().__init__(reason)
        self.reason,self.case_id,self.phase,self.job=reason,case_id,phase,job


class Docker:
    def __init__(self,image):
        if not shutil.which('docker'):raise RuntimeError('Docker is unavailable; no execution performed')
        result=subprocess.run(['docker','image','inspect',image],capture_output=True,check=True,timeout=20)
        info=json.loads(result.stdout)
        if len(info)!=1 or not re.fullmatch('sha256:[a-f0-9]{64}',info[0]['Id']):raise ValueError('local image identity')
        self.image_id=info[0]['Id']
    def run(self,root,output,argv,phase,timeout_s=None):
        if not argv or argv[:3]!=['python','-I','-B']:raise ValueError('sandbox argv')
        root=Path(root);output=Path(output);output.mkdir(exist_ok=True,mode=0o777);output.chmod(0o777)
        for path in (root,*root.rglob('*')):path.chmod(0o755 if path.is_dir() else 0o644)
        name='c06-'+uuid.uuid4().hex;limit=120 if phase=='train' else 30
        if timeout_s is not None:
            if timeout_s<=0:raise RuntimeError('task wall budget exhausted')
            limit=min(limit,timeout_s)
        cmd=['docker','create','--pull','never','--name',name,'--user','65532:65532','--network','none',
             '--log-driver','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','1','--memory','512m',
             '--memory-swap','512m','--pids-limit','64','--tmpfs','/tmp:rw,noexec,nosuid,size=64m',
             '--mount',f'type=bind,src={root},dst=/candidate,readonly',
             '--mount',f'type=bind,src={output},dst=/outputs','--workdir','/candidate',self.image_id,*argv]
        started=time.monotonic();job=None
        try:
            created=subprocess.run(cmd,capture_output=True,check=True,timeout=20);job=created.stdout.decode().strip()
            if not re.fullmatch('[a-f0-9]{64}',job):raise ValueError('container identity')
            # Candidate logs remain in Docker, not an unbounded host capture_output pipe.
            subprocess.run(['docker','start',job],capture_output=True,check=True,timeout=20)
            completed=subprocess.run(['docker','wait',job],capture_output=True,check=True,timeout=limit)
            exit_code=int(completed.stdout.decode().strip())
            inspected=json.loads(subprocess.run(['docker','inspect',job],capture_output=True,check=True,timeout=20).stdout)[0]
            if inspected['Image']!=self.image_id or inspected['State']['Running'] or inspected['State']['ExitCode']!=exit_code:raise ValueError('container audit binding')
            return dict(exit_code=exit_code,job_id=job,image_id=self.image_id,duration_seconds=time.monotonic()-started)
        finally:
            subprocess.run(['docker','rm','--force',job or name],capture_output=True,timeout=20)


def copy_outputs(root):
    found=output_files(root)
    return {name:read_bytes(root,name,artifact_limit(name)) for name in found}


def write_artifact(candidate,name,value):
    components=parts(name)
    with root_fd(candidate) as root:
        folder=os.dup(root)
        try:
            for component in components[:-1]:
                try:os.mkdir(component,mode=0o755,dir_fd=folder)
                except FileExistsError:pass
                child=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=folder)
                os.close(folder);folder=child
            flags=os.O_WRONLY|os.O_NOFOLLOW|os.O_NONBLOCK
            try:fd=os.open(components[-1],flags|os.O_CREAT|os.O_EXCL,0o644,dir_fd=folder)
            except FileExistsError:fd=os.open(components[-1],flags,dir_fd=folder)
            with os.fdopen(fd,'wb') as stream:
                info=os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:raise ValueError('unsafe candidate output')
                os.ftruncate(stream.fileno(),0);stream.write(value)
        finally:os.close(folder)


def run(candidate_dir,evaluation_dir,bundle_dir,task_id,workspace,image,*,prime=False):
    from benchmark.grader import grade
    candidate=Path(candidate_dir).absolute();evaluation=Path(evaluation_dir).absolute();work=Path(workspace).absolute()
    bundle,index,_,_=load_bundle(bundle_dir);task=task_spec(task_id)
    deadline=time.monotonic()+task['resources']['wall_seconds']
    # No host code execution fallback. Inspect Docker before any execution evidence is written.
    docker=Docker(image)
    if not evaluation.exists():prepare(task_id,candidate,evaluation,bundle)
    candidate,evaluation,p,_,_,_,_=policy(candidate,evaluation)
    work=outside(work,candidate,evaluation)
    if work==bundle or work in bundle.parents or bundle in work.parents:raise ValueError('workspace/bundle overlap')
    work.mkdir(mode=0o700,exist_ok=False)
    p['image_id']=docker.image_id;(evaluation/'policy.json').write_bytes(encode(p))
    entries=index['tasks'][task_id]
    def execute(entry,folder,initial):
        case=load_case(bundle,entry);result={};previous_model=None;last={}
        folder.mkdir();output=folder/'live-output';write_files(output,initial)
        for phase in phases(task_id):
            if phase=='predict':
                output=folder/'predict-live-output';output.mkdir(mode=0o777)
            root=folder/(phase+'-runtime');write_files(root,runtime(candidate,task,case,phase,previous_model))
            before=output_files(output)
            # Controlled warm state must be writable by the non-root container.
            for path in (output,*output.rglob('*')):path.chmod(0o777 if path.is_dir() else 0o666)
            job=docker.run(root,output,argv_for(task,phase),phase,timeout_s=deadline-time.monotonic())
            frozen=folder/(phase+'-stopped-output');contents=copy_outputs(output);write_files(frozen,contents)
            result[phase]=dict(runtime_dir=str(root),output_dir=str(frozen),before_files=before,**job)
            if phase=='train':previous_model=contents.get('artifacts/model.json')
            last.update(contents)
            if job['exit_code']!=case['expected_exit_code']:raise CandidateFailure('unexpected_exit',case['case_id'],phase,job)
        return result,last
    if prime:
        _,artifacts=execute(entries[0],work/'prime',{})
        if set(artifacts)!=set(task['artifacts']):raise ValueError('primary artifacts missing')
        for name,value in artifacts.items():write_artifact(candidate,name,value)
    frozen_digest=snapshot(candidate)['sha256'];results={};prior={}
    for entry in entries:
        case=load_case(bundle,entry);initial=prior[case['state_source_case']] if case['state_source_case'] else case['preseed']
        result,artifacts=execute(entry,work/entry['case_id'],initial)
        results[entry['case_id']]=result;prior[entry['case_id']]=artifacts
    if snapshot(candidate)['sha256']!=frozen_digest:raise ValueError('candidate changed while sandbox was running')
    collect(candidate,evaluation,results)
    return grade(task_id,candidate,evaluation)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('candidate-dir','evaluation-dir','bundle-dir','workspace'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--task-id',required=True);p.add_argument('--image',required=True);p.add_argument('--prime',action='store_true')
    args=vars(p.parse_args())
    try:result=run(**args)
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError):
        print(json.dumps(dict(passed=False,checks=[dict(name='trusted_execution',passed=False,detail='Docker execution unavailable or failed; no success evidence accepted')],metrics={'execution_verified':0})));raise SystemExit(1)
    print(json.dumps(result,sort_keys=True));raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
