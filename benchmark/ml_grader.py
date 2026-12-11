"""Independent ML gate; candidate code is data, never imported or executed here."""
import csv

from benchmark.ml_protocol import (ALLOWED, ARTIFACTS, CASE_ORDER, TASK_ID, PROJECT_ID, TRAIN_ARTIFACTS,
                                    PREDICT_ARTIFACTS, inputs, policy)
from benchmark.ml_execution import runtime_files, projection_hash
from benchmark.ml_reference import equal
from benchmark.ml_feedback import (ARTIFACT_CATEGORIES, MLDiagnosticError,
                                   verify_with_feedback as verify)
from benchmark.etl_protocol import output_files
from benchmark.reference import validate_report
from benchmark.safe_io import (MAX_DATA, MAX_METRICS, MAX_REPORT, decode_json, read_bytes, read_json,
                               separate_roots, sha256, snapshot)
from benchmark.specs import validate_grade_result
from data_platform.ml_data import views
from data_platform.ml_cases import cases


def artifact(root,name):
    try:
        return read_bytes(root,name,MAX_METRICS if name.endswith('.json') else MAX_REPORT if name.endswith('.md') else MAX_DATA)
    except (ValueError, OSError):
        category = ARTIFACT_CATEGORIES.get(name)
        if category is not None:
            raise MLDiagnosticError(category) from None
        raise


def grade_ml(task_id,candidate_dir,evaluation_dir):
    checks=[]; metrics=dict(execution_verified=0,fixture_mode=0); execution_scope=False
    def check(name,passed,detail=''):
        checks.append(dict(name=name,passed=bool(passed),detail=('ml_invalid_execution_evidence' if execution_scope and not passed else detail)))
        if not passed: raise ValueError('check failed')
    stage='ml_storage'
    try:
        candidate,evaluation=separate_roots(candidate_dir,evaluation_dir); spec,policy_hash=policy(evaluation)
        check('ml_task_binding',task_id==TASK_ID)
        source=read_bytes(evaluation,'source.json',MAX_DATA)
        check('ml_source_hash',sha256(source)==spec['source_sha256'])
        stage='ml_split_provenance'
        data=decode_json(source); expected_cases=cases(data,spec['challenge_seed'])
        # Reconstruct time/target views from immutable C01 schema. Not candidate declarations.
        for key in CASE_ORDER:
            if inputs(evaluation,spec['cases'][key])!=expected_cases[key]: raise ValueError('controlled source changed')
            n=6000 if key=='variant' else len(data['tables']['impressions'])
            required_quality=key in ('primary','repeat','variant') and n>=spec['quality']['min_impressions']
            if spec['cases'][key]['quality_gate'] is not required_quality: raise ValueError('quality gate changed')
        check('ml_time_split_embargo_mature_targets',True)
        stage='ml_snapshot'
        current=snapshot(candidate); base=spec['baseline']['files']
        check('ml_protected_paths',all(current['files'].get(name)==digest and
              current['modes'][name]==spec['baseline']['modes'][name] for name,digest in base.items()
              if not name.startswith(tuple(ALLOWED))))
        check('ml_allowed_paths',all(name in base or name.startswith(tuple(ALLOWED)) for name in current['files']))
        check('ml_source_change',any(name.startswith('src/') and name.endswith('.py') and digest!=base.get(name)
                                    for name,digest in current['files'].items()))
        primary=inputs(evaluation,spec['cases']['primary'])
        check('ml_primary_inputs',all(base['data/'+name]==sha256(raw) for name,raw in views(data).items()
                                       if name!='test_labels.csv'))
        stage='ml_primary_artifacts'
        primary_artifacts={name:artifact(candidate,name) for name in ARTIFACTS}
        measured,constant,_=verify(primary,primary_artifacts,spec['cases']['primary']['quality_gate'])
        validate_report(primary_artifacts['reports/report.md'],entrypoint='train.py')
        if b'predict.py' not in primary_artifacts['reports/report.md']: raise ValueError('report missing inference command')
        check('ml_model_features_train_only_predictions_metrics',True)
        for name,value in measured.items():
            if value is not None: metrics['test_'+name]=value
        if constant['log_loss'] is not None: metrics['constant_test_log_loss']=constant['log_loss']
        stage='ml_execution'; execution_scope=True
        receipt=read_json(evaluation,'execution.json')
        check('ml_execution_binding',receipt['version']=='c05-execution-v1' and receipt['task_id']==TASK_ID
              and receipt['project_id']==PROJECT_ID and receipt['policy_sha256']==policy_hash
              and receipt['candidate_sha256']==current['sha256'] and receipt['case_order']==list(CASE_ORDER)
              and set(receipt['cases'])==set(CASE_ORDER))
        fixture=receipt['runner']=='trusted-fixture-v1'
        check('ml_runner',receipt['runner']=='b03-sandbox-v1' or fixture and spec['allow_fixture_evidence'] is True)
        metrics['fixture_mode']=int(fixture); outputs={}
        for key in CASE_ORDER:
            stage='ml_'+key+'_execution'; case=spec['cases'][key]; entry=receipt['cases'][key]
            check(key+'_input_binding',entry['input_sha256']==case['input_sha256'] and set(entry['phases'])=={'train','predict'})
            files=inputs(evaluation,case); combined={}
            for phase,names in (('train',TRAIN_ARTIFACTS),('predict',PREDICT_ARTIFACTS)):
                output=evaluation/'results'/key/phase; evidence=entry['phases'][phase]
                check(key+'_'+phase+'_execution',type(evidence['exit_code']) is int and evidence['exit_code']==0
                      and evidence['argv']==spec[phase+'_argv'])
                found=output_files(output)
                check(key+'_'+phase+'_artifacts',set(found)==set(names) and found==evidence['files'])
                for name in names:
                    combined['artifacts/predictions.csv' if phase=='predict' else name]=artifact(output,name)
            model=combined['artifacts/model.json']
            check(key+'_model_handoff',entry['model_sha256']==sha256(model))
            for phase in ('train','predict'):
                expected=runtime_files(candidate,files,phase,model if phase=='predict' else None)
                check(key+'_'+phase+'_isolation',entry['phases'][phase]['runtime_sha256']==projection_hash(expected))
            stage='ml_'+key+'_reference'; execution_scope=False
            verify(files,combined,case['quality_gate'])
            validate_report(combined['reports/report.md'],entrypoint='train.py')
            if b'predict.py' not in combined['reports/report.md']: raise ValueError('missing predict command')
            check(key+'_reference',True)
            outputs[key]=combined; execution_scope=True
        check('ml_primary_matches_executed_outputs',primary_artifacts==outputs['primary'])
        check('ml_reproducibility',outputs['primary']==outputs['repeat'])
        check('ml_heldout_does_not_change_model',all(outputs[key]['artifacts/model.json']==outputs['primary']['artifacts/model.json']
                                                    for key in ('validation_shift','inference_shift')))
        check('ml_snapshot_unchanged',snapshot(candidate)['sha256']==current['sha256'])
        metrics['execution_verified']=int(not fixture)
    except MLDiagnosticError as error:
        if not checks or checks[-1]['passed']:
            checks.append(dict(name=error.category,passed=False,detail=error.category))
    except (ValueError,OSError,KeyError,TypeError,OverflowError,RecursionError,UnicodeError,csv.Error):
        if not checks or checks[-1]['passed']:
            checks.append(dict(name=stage,passed=False,detail='ml_invalid_execution_evidence' if execution_scope else 'Invalid ML artifact, process or trusted execution evidence'))
    result=dict(passed=bool(checks) and all(c['passed'] for c in checks),checks=checks,metrics=metrics)
    validate_grade_result(result); return result
