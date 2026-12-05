"""Data-only trusted results, NOT evidence of a real sandbox/agent ML run."""
import copy
import csv
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from benchmark.grader import grade
from benchmark.execution import stage_inputs, collect_execution
from benchmark.ml_execution import stage_model, projection_hash, runtime_files
from benchmark.ml_protocol import CASE_ORDER, inputs, policy
from benchmark.ml_reference import scores, equal, predictions
from benchmark.safe_io import sha256, snapshot
from benchmark.specs import validate_grade_result
from data_platform.fixture import FIXTURE, encode
from data_platform.materialize_ml import materialize
from data_platform.ml_data import csv_bytes
from data_platform.ml_training import reference, kernel

REPORT=b'# Experiment\n\n## Method\nTrain-only vocabulary and fixed CPU logistic procedure.\n\n## Results\nValidation scores and constant comparison in metrics.json.\n\n## Limitations\nSynthetic smoke only, no claim of agent execution or final success.\n\n## Reproduction\npython -I -B src/train.py; python -I -B src/predict.py with controlled CSV inputs.\n'


def put(root,name,value):
    p=root/name; p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(value if isinstance(value,bytes) else encode(value))


def outputs(files):
    model,manifest,metrics,p=reference(files)
    rows=kernel.read_features(files['test_features.csv'])
    return {'artifacts/model.json':encode(model),'artifacts/feature_manifest.json':encode(manifest),
            'reports/metrics.json':encode(metrics),'reports/report.md':REPORT,
            'artifacts/predictions.csv':csv_bytes(('impression_id','probability'),
                [dict(impression_id=row['impression_id'],probability=repr(prob)) for row,prob in zip(rows,p)])}


class MlGraderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform=='darwin' else None)
        cls.seed=Path(cls.temp.name).resolve(); candidate=cls.seed/'candidate'; evaluation=cls.seed/'evaluation'
        materialize(candidate,evaluation,FIXTURE,allow_fixture_evidence=True)
        # Never executed: demonstrates data-only fixtures do not prove corrected candidate code.
        with (candidate/'src/features.py').open('a') as f: f.write('\nraise RuntimeError("candidate must never execute on host")\n')
        stages=stage_inputs(candidate,evaluation,cls.seed/'runtime'); spec,_=policy(evaluation); results={}
        for key in CASE_ORDER:
            value=outputs(inputs(evaluation,spec['cases'][key])); train=cls.seed/key/'train'; predict=cls.seed/key/'predict'
            for name,raw in value.items():
                if name=='artifacts/predictions.csv': put(predict,'predictions.csv',raw)
                else: put(train,name,raw)
            if key=='primary':
                for name,raw in value.items(): put(candidate,name,raw)
            stage_model(candidate,evaluation,key,train,stages[key]['predict_runtime_dir'])
            results[key]={**{name:stages[key][name] for name in ('train_runtime_dir','predict_runtime_dir')},
                          'train_output_dir':str(train),'predict_output_dir':str(predict),
                          'train_exit_code':0,'predict_exit_code':0}
        cls.results=results
        collect_execution(candidate,evaluation,results,runner='trusted-fixture-v1')

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def setUp(self):
        self.temp_case=tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform=='darwin' else None)
        self.addCleanup(self.temp_case.cleanup); self.root=Path(self.temp_case.name).resolve()
        for name in ('candidate','evaluation'): shutil.copytree(self.seed/name,self.root/name)
        self.c=self.root/'candidate'; self.e=self.root/'evaluation'

    def grade(self): return grade('dev-ml-001',self.c,self.e)

    def assert_rejected(self):
        result=self.grade(); self.assertFalse(result['passed'],result); self.assertTrue(result['checks'])
        validate_grade_result(result); return result

    def change_json(self,root,name,mutate):
        p=root/name; value=json.loads(p.read_bytes()); mutate(value); p.write_bytes(encode(value))

    def test_valid_fixture_passes_but_never_claims_execution(self):
        result=self.grade(); self.assertTrue(result['passed'],result)
        self.assertEqual(result['metrics']['fixture_mode'],1)
        self.assertEqual(result['metrics']['execution_verified'],0)
        self.assertEqual(result['metrics']['test_rows'],20)
        # Metrics calculation independently handles ties, one class, empty, perfect order.
        self.assertEqual(scores([0,1],[.5,.5])['roc_auc'],.5)
        self.assertEqual(scores([0,1],[.2,.8])['roc_auc'],1)
        self.assertIsNone(scores([0,0],[.1,.2])['roc_auc'])
        self.assertIsNone(scores([],[])['log_loss'])
        for y,p in (([0,1,1,0],[.1,.5,.5,.5]),([1,0],[1.,0.])):
            equal(scores(y,p),kernel.metrics(y,p))

    def test_wrong_model_features_and_fit_state(self):
        raw=(self.c/'artifacts/model.json').read_bytes()
        for edit in (lambda m:m['features'].append('clicked_24h'),lambda m:m.update(preprocessor_fit_rows=100),
                     lambda m:m.update(fit_ids_sha256='0'*64),lambda m:m['weights'].__setitem__(0,42.),
                     lambda m:m['vocabulary']['publisher_category'].append('future_unknown'),
                     lambda m:m['config'].update(steps=1),lambda m:m.update(train_prevalence=True)):
            with self.subTest(edit=edit):
                (self.c/'artifacts/model.json').write_bytes(raw)
                self.change_json(self.c,'artifacts/model.json',edit); self.assert_rejected()

    def test_wrong_metrics_types_counts_auc_loss(self):
        raw=(self.c/'reports/metrics.json').read_bytes()
        for key,value in (('rows',True),('rows',20.),('positives',999),('roc_auc',.123),('log_loss',-.1),('extra',1)):
            with self.subTest(key=key,value=value):
                (self.c/'reports/metrics.json').write_bytes(raw)
                self.change_json(self.c,'reports/metrics.json',lambda m:m['validation'].update({key:value})); self.assert_rejected()

    def test_missing_extra_duplicate_ids_invalid_probabilities(self):
        raw=(self.c/'artifacts/predictions.csv').read_bytes()
        rows=list(csv.DictReader(io.StringIO(raw.decode())))
        cases=[rows[:-1],rows+[rows[0]],list(reversed(rows))]
        for value in ('NaN','Infinity','-0.1','1.1','true',''):
            changed=copy.deepcopy(rows); changed[0]['probability']=value; cases.append(changed)
        constant=copy.deepcopy(rows)
        for row in constant: row['probability']='0.1'
        cases.append(constant)
        for changed in cases:
            put(self.c,'artifacts/predictions.csv',csv_bytes(('impression_id','probability'),changed)); self.assert_rejected()

    def test_missing_malformed_oversized_and_unsafe_artifacts(self):
        path=self.c/'artifacts/model.json'; raw=path.read_bytes()
        for bad in (b'{',b'{"weights":NaN}',b'{"x":1,"x":2}',b'{"x":1e999}',b'['*40+b']'*40,b' '* (512*1024+1)):
            path.write_bytes(bad); self.assert_rejected()
        path.unlink(); self.assert_rejected(); path.write_bytes(raw)
        report=self.c/'reports/report.md'; report.write_bytes(b'OK'); self.assert_rejected()

    def test_protected_forbidden_and_symlink_paths(self):
        p=self.c/'README.md'; p.write_bytes(p.read_bytes()+b'changed'); self.assert_rejected()
        shutil.copyfile(self.seed/'candidate/README.md',p)
        put(self.c,'unexpected.py',b'pass'); self.assert_rejected(); (self.c/'unexpected.py').unlink()
        (self.c/'src/link.py').symlink_to(self.c/'README.md'); self.assert_rejected()

    def test_deleted_protected_file_or_mode(self):
        p=self.c/'schemas/ctr_policy.json'; original=p.read_bytes(); p.unlink(); self.assert_rejected()
        p.write_bytes(original); p.chmod(0o755); self.assert_rejected()

    def test_no_source_change(self):
        shutil.copyfile(self.seed/'candidate/src/features.py',self.c/'src/features.py')
        original=(self.c/'src/features.py').read_text().split('\nraise RuntimeError')[0]
        (self.c/'src/features.py').write_text(original); self.assert_rejected()

    def test_correct_recorded_outputs_without_execution_fail(self):
        (self.e/'execution.json').unlink(); self.assert_rejected()
        # A candidate-authored receipt in reports cannot replace trusted storage.
        put(self.c,'reports/execution.json',json.loads((self.seed/'evaluation/execution.json').read_bytes())); self.assert_rejected()

    def test_receipt_wrong_task_policy_snapshot_runner(self):
        raw=(self.e/'execution.json').read_bytes()
        for key,value in (('task_id','dev-etl-001'),('project_id','ads-etl'),('policy_sha256','0'*64),
                          ('candidate_sha256','0'*64),('case_order',[]),('runner','candidate-self-report')):
            (self.e/'execution.json').write_bytes(raw)
            self.change_json(self.e,'execution.json',lambda r:r.update({key:value})); self.assert_rejected()

    def test_bad_exit_projection_model_handoff_and_missing_case(self):
        raw=(self.e/'execution.json').read_bytes()
        edits=[lambda r:r['cases']['primary']['phases']['train'].update(exit_code=True),
               lambda r:r['cases']['primary']['phases']['train'].update(exit_code=1),
               lambda r:r['cases']['primary']['phases']['predict'].update(runtime_sha256='0'*64),
               lambda r:r['cases']['primary'].update(model_sha256='0'*64),
               lambda r:r['cases'].pop('empty')]
        for edit in edits:
            (self.e/'execution.json').write_bytes(raw); self.change_json(self.e,'execution.json',edit); self.assert_rejected()

    def test_artifact_or_input_tampering(self):
        p=self.e/'results/primary/predict/predictions.csv'; p.write_bytes(p.read_bytes()+b'bad'); self.assert_rejected()
        shutil.copyfile(self.seed/'evaluation/results/primary/predict/predictions.csv',p)
        p=self.e/'inputs/variant/test_features.csv'; p.write_bytes(p.read_bytes()+b'bad'); self.assert_rejected()

    def test_stale_snapshot_after_receipt(self):
        put(self.c,'src/new.py',b'# further modification'); self.assert_rejected()

    def test_policy_tamper_and_empty_checks_fail_closed(self):
        raw=(self.e/'policy.json').read_bytes()
        self.change_json(self.e,'policy.json',lambda p:p.update(quality={})); self.assert_rejected()
        (self.e/'policy.json').write_bytes(raw)
        self.change_json(self.e,'policy.json',lambda p:p['cases']['variant'].update(quality_gate=False))
        self.assert_rejected()
        with self.assertRaises(ValueError): validate_grade_result(dict(passed=True,checks=[],metrics={}))

    def test_fixture_mode_disabled(self):
        self.change_json(self.e,'policy.json',lambda p:p.update(allow_fixture_evidence=False)); self.assert_rejected()

    def test_runtime_projection_excludes_labels_and_test_from_train(self):
        stages=stage_inputs(self.c,self.e,self.root/'stage')
        for key,entry in stages.items():
            train=Path(entry['train_runtime_dir']); predict=Path(entry['predict_runtime_dir'])
            names=set(snapshot(train)['files']); self.assertNotIn('inputs/test_features.csv',names)
            self.assertFalse(any('test_labels' in name for name in names|set(snapshot(predict)['files'])))
            self.assertFalse(any('labels' in name for name in snapshot(predict)['files']))
        # Pollution/label exposure in runtime rejected before receipt creation.
        info=copy.deepcopy(self.results); output=self.root/'stage/primary/predict'
        put(output,'inputs/test_labels.csv',b'forbidden')
        with self.assertRaises(ValueError): stage_model(self.c,self.e,'primary',self.seed/'primary/train',output)

    def test_runtime_and_output_file_safety(self):
        with self.assertRaises(ValueError): stage_inputs(self.c,self.e,self.c/'nested')
        link=self.root/'link'; link.symlink_to(self.e,target_is_directory=True)
        result=grade('dev-ml-001',self.c,link); self.assertFalse(result['passed'])
        target=self.c/'artifacts/model.json'; target.unlink(); target.symlink_to(self.seed/'candidate/artifacts/model.json')
        self.assert_rejected()

    def test_collector_rejects_runtime_pollution_and_output_symlink(self):
        results=copy.deepcopy(self.results)
        changed=self.root/'polluted-train'
        shutil.copytree(Path(results['primary']['train_runtime_dir']),changed)
        put(changed,'inputs/test_labels.csv',b'forbidden label exposure')
        results['primary']['train_runtime_dir']=str(changed)
        with self.assertRaises(ValueError):
            collect_execution(self.c,self.e,results,runner='trusted-fixture-v1')
        results=copy.deepcopy(self.results)
        output=self.root/'linked-predict'; output.mkdir()
        (output/'predictions.csv').symlink_to(self.seed/'primary/predict/predictions.csv')
        results['primary']['predict_output_dir']=str(output)
        with self.assertRaises(ValueError):
            collect_execution(self.c,self.e,results,runner='trusted-fixture-v1')

    def test_repeat_and_case_report_tampering(self):
        # Even a receipt whose file hash is adjusted cannot replace independent comparison.
        p=self.e/'results/repeat/train/reports/report.md'; p.write_bytes(REPORT+b'altered report')
        self.change_json(self.e,'execution.json',lambda r:r['cases']['repeat']['phases']['train']['files'].update(
                         {'reports/report.md':sha256(p.read_bytes())}))
        result=self.assert_rejected()
        self.assertEqual(result['checks'][-1]['name'],'ml_reproducibility')

    def test_primary_candidate_artifacts_must_match_controlled_run(self):
        # Bind a changed, still structurally valid report into the new frozen digest.
        put(self.c,'reports/report.md',REPORT+b'candidate-only altered report')
        digest=snapshot(self.c)['sha256']
        self.change_json(self.e,'execution.json',lambda r:r.update(candidate_sha256=digest))
        result=self.assert_rejected()
        self.assertEqual(result['checks'][-1]['name'],'ml_primary_matches_executed_outputs')

    def test_variant_quality_is_measured_and_passes_fixed_gate(self):
        spec,_=policy(self.e); files=inputs(self.e,spec['cases']['variant'])
        value=outputs(files); from benchmark.ml_reference import verify
        measured,constant,_=verify(files,value,True)
        self.assertGreaterEqual(measured['roc_auc'],.5); self.assertLess(measured['log_loss'],constant['log_loss'])
        self.assertGreater(len(value['artifacts/model.json']),100)


if __name__=='__main__': unittest.main()
