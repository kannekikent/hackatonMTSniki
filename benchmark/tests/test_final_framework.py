"""Public harness/security probes with a toy evaluator, never the private final suite."""
import base64,copy,json,os,shutil,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from benchmark.final_bundle import verify_bundle,decode_files
from benchmark.final_catalog import catalog
from benchmark.final_driver import Docker,write_artifact
from benchmark.final_execution import prepare,runtime,collect,policy
from benchmark.final_grader import grade_final
from benchmark.ml_execution import write_files,hashes
from benchmark.safe_io import sha256,snapshot
from data_platform.fixture import encode
from data_platform.materialize_final import materialize

TOY=b'''import json\ndef verify(task_id,files,artifacts):\n if json.loads(artifacts['reports/metrics.json'])!={'toy_sentinel':17}:raise ValueError('toy mismatch')\n return {}\n'''


class FinalFrameworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform=='darwin' else None)
        cls.seed=Path(cls.temp.name).resolve();materialize('final-analytics-001',cls.seed/'baseline')
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def setUp(self):
        self.temp_case=tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform=='darwin' else None);self.addCleanup(self.temp_case.cleanup)
        self.root=Path(self.temp_case.name).resolve();self.c=self.root/'candidate';self.e=self.root/'evaluation';self.b=self.root/'bundle'
        shutil.copytree(self.seed/'baseline',self.c);self.b.mkdir()
        case=dict(case_id='primary',inputs={'smoke.json':base64.b64encode(b'{}').decode()},preseed={},expected_exit_code=0,state_source_case=None)
        (self.b/'case.json').write_bytes(encode(case));(self.b/'evaluator_core.py').write_bytes(TOY)
        contracts=[{k:v for k,v in t.items() if k!='readiness'} for t in catalog()['tasks']]
        index=dict(version='c06-final-v1',public_code_sha256={},public_contracts_sha256=sha256(encode(contracts)),tasks={'final-analytics-001':[dict(case_id='primary',path='case.json',sha256=sha256(encode(case)))]})
        (self.b/'bundle.json').write_bytes(encode(index))
        self.expected={'tree_sha256':snapshot(self.b)['sha256']}
        p=patch('benchmark.final_bundle.commitment',return_value=self.expected);p.start();self.addCleanup(p.stop)
        prepare('final-analytics-001',self.c,self.e,self.b,allow_fixture_evidence=True)
        write_artifact(self.c,'src/sentinel.py',b'raise RuntimeError("never executed on host")\n')
        self.artifacts={'reports/metrics.json':encode({'toy_sentinel':17}),'reports/report.md':b'toy report'}
        for name,raw in self.artifacts.items():write_artifact(self.c,name,raw)
        task=next(t for t in catalog()['tasks'] if t['task_id']=='final-analytics-001')
        case['inputs']={'smoke.json':b'{}'}
        self.runtime=self.root/'runtime';write_files(self.runtime,runtime(self.c,task,case,'run'))
        self.output=self.root/'output';write_files(self.output,self.artifacts)
        self.results={'primary':{'run':dict(runtime_dir=str(self.runtime),output_dir=str(self.output),exit_code=0,before_files={},job_id='fixture-job',image_id='sha256:'+'0'*64,duration_seconds=0.0)}}
        collect(self.c,self.e,self.results,runner='trusted-fixture-v1')
    def result(self):return grade_final('final-analytics-001',self.c,self.e)
    def reject(self):
        result=self.result();self.assertFalse(result['passed'],result);self.assertTrue(result['checks'])
        self.assertEqual(result['metrics']['execution_verified'],0)
    def change(self,relative,change):
        path=self.e/relative;value=json.loads(path.read_bytes());change(value);path.write_bytes(encode(value))
    def test_toy_fixture_passes_and_never_claims_real_execution(self):
        result=self.result();self.assertTrue(result['passed'],result)
        self.assertEqual(result['metrics']['fixture_mode'],1);self.assertEqual(result['metrics']['execution_verified'],0)
    def test_changed_bundle_is_rejected_before_code_loading(self):
        (self.b/'evaluator_core.py').write_bytes(b'raise RuntimeError("must not execute")')
        with self.assertRaises(ValueError):verify_bundle(self.b,self.expected)
        self.reject()
    def test_wrong_output_does_not_pass_even_with_digest_changes(self):
        raw=encode({'toy_sentinel':99});write_artifact(self.c,'reports/metrics.json',raw);write_artifact(self.e/'results/primary','reports/metrics.json',raw)
        self.change('execution.json',lambda r:(r.update(candidate_sha256=snapshot(self.c)['sha256']),r['cases']['primary']['phases']['run']['files'].update({'reports/metrics.json':sha256(raw)})))
        self.reject()
    def test_wrong_task_policy_stale_digest_job_or_exit(self):
        p=self.e/'execution.json';original=p.read_bytes()
        for change in (lambda r:r.update(task_id='final-ml-001'),lambda r:r.update(policy_sha256='0'*64),
                       lambda r:r.update(candidate_sha256='0'*64),lambda r:r.update(case_order=[]),
                       lambda r:r['cases']['primary']['phases']['run'].update(exit_code=True),
                       lambda r:r['cases']['primary']['phases']['run'].update(runtime_sha256='0'*64),
                       lambda r:r['cases']['primary']['phases']['run'].update(before_files={'untrusted':'0'*64})):
            p.write_bytes(original);self.change('execution.json',change);self.reject()
    def test_missing_evidence_and_candidate_receipt_fail(self):
        raw=(self.e/'execution.json').read_bytes();(self.e/'execution.json').unlink();write_artifact(self.c,'reports/execution.json',raw);self.reject()
    def test_protected_files_and_forbidden_paths(self):
        path=self.c/'tests/test_public.py';original=path.read_bytes();path.write_bytes(b'pass\n');self.reject();path.write_bytes(original)
        write_artifact(self.c,'forbidden.py',b'pass');self.reject()
    def test_fixture_runner_requires_opt_in(self):
        self.change('policy.json',lambda p:p.update(allow_fixture_evidence=False));self.reject()
    def test_model_projection_and_runtime_pollution_fail(self):
        (self.runtime/'inputs/test_labels.csv').write_bytes(b'forbidden')
        e=self.root/'new-evaluation';prepare('final-analytics-001',self.c,e,self.b,allow_fixture_evidence=True)
        with self.assertRaises(ValueError):collect(self.c,e,self.results,runner='trusted-fixture-v1')
    def test_bundle_and_candidate_roots_cannot_overlap(self):
        with self.assertRaises(ValueError):prepare('final-analytics-001',self.c,self.c/'eval',self.b)
        with self.assertRaises(ValueError):decode_files({'../escape':base64.b64encode(b'x').decode()})
        with self.assertRaises(ValueError):decode_files({'file':'%%%bad'})
    def test_safe_artifact_writer_rejects_symlink_and_hardlink_without_truncating(self):
        outside=self.root/'outside';outside.write_bytes(b'preserve')
        link=self.c/'reports/link';link.symlink_to(outside)
        with self.assertRaises((ValueError,OSError)):write_artifact(self.c,'reports/link',b'wrong')
        self.assertEqual(outside.read_bytes(),b'preserve')
        hard=self.c/'reports/hard';os.link(outside,hard)
        with self.assertRaises((ValueError,OSError)):write_artifact(self.c,'reports/hard',b'wrong')
        self.assertEqual(outside.read_bytes(),b'preserve')
        folder=self.c/'redirect';folder.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises((ValueError,OSError)):write_artifact(self.c,'redirect/new',b'wrong')
        self.assertFalse((self.root/'new').exists())
    def test_private_generation_seed_is_not_mounted_with_controlled_source(self):
        from benchmark.final_execution import phase_inputs
        files=phase_inputs('final-analytics-001',{'inputs':{'smoke.json':encode({'seed':123,'schema_version':'1.0','tables':{}})}},'run')
        projected=json.loads(files['smoke.json'])
        self.assertNotIn('seed',projected);self.assertEqual(projected['tables'],{})

    def test_no_host_execution_fallback_without_docker(self):
        with patch('benchmark.final_driver.shutil.which',return_value=None),patch('benchmark.final_driver.subprocess.run') as proc:
            with self.assertRaises(RuntimeError):Docker('python:3.11')
            proc.assert_not_called()

    def test_docker_job_uses_hardened_mounts_and_audited_container_identity(self):
        import subprocess
        docker=Docker.__new__(Docker);docker.image_id='sha256:'+'1'*64;job='2'*64
        completed=lambda raw=b'':subprocess.CompletedProcess([],0,stdout=raw,stderr=b'')
        audit=json.dumps([{'Image':docker.image_id,'State':{'Running':False,'ExitCode':0}}]).encode()
        with patch('benchmark.final_driver.subprocess.run',side_effect=[completed(job.encode()),completed(),completed(b'0\n'),completed(audit),completed()]) as proc:
            record=docker.run(self.runtime,self.root/'docker-output',['python','-I','-B','src/analyze.py'],'run')
        self.assertEqual(record['job_id'],job);self.assertEqual(record['exit_code'],0)
        create=proc.call_args_list[0].args[0]
        for flag in ('--read-only','--network','--cap-drop','--pids-limit','--memory-swap','--security-opt','--log-driver'):
            self.assertIn(flag,create)
        self.assertIn('none',create);self.assertIn('65532:65532',create)
        self.assertIn('type=bind,src='+str(self.runtime)+',dst=/candidate,readonly',create)
        self.assertEqual(proc.call_args_list[-1].args[0],['docker','rm','--force',job])
    def test_docker_timeout_cleans_up_and_cannot_return_success(self):
        import subprocess
        docker=Docker.__new__(Docker);docker.image_id='sha256:'+'1'*64;job='2'*64
        completed=lambda raw=b'':subprocess.CompletedProcess([],0,stdout=raw,stderr=b'')
        with patch('benchmark.final_driver.subprocess.run',side_effect=[completed(job.encode()),completed(),subprocess.TimeoutExpired('docker wait',30),completed()]) as proc:
            with self.assertRaises(subprocess.TimeoutExpired):
                docker.run(self.runtime,self.root/'timeout-output',['python','-I','-B','src/analyze.py'],'run')
        self.assertEqual(proc.call_args_list[-1].args[0],['docker','rm','--force',job])



if __name__=='__main__':unittest.main()
