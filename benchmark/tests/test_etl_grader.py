"""Trusted DATA-ONLY result fixtures, never claimed as sandbox or GigaChat runs."""
import copy
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmark.execution import collect_execution, stage_inputs
from benchmark.etl_protocol import CASE_ORDER, TASK_ID, inputs, policy
from benchmark.etl_reference import ARTIFACTS, HEADER, reference
from benchmark.grader import grade
from benchmark.safe_io import MAX_METRICS, sha256
from benchmark.specs import validate_grade_result
from data_platform.etl_data import raw_files
from data_platform.fixture import encode, make_fixture
from data_platform.materialize_etl import materialize

REPORT = ('# ETL fixture\n\n## Method\nIndependent data-only fixture construction.\n\n'
          '## Results\nStructured fixture results for validator unit tests.\n\n'
          '## Limitations\nNo candidate code, sandbox or GigaChat was executed.\n\n'
          '## Reproduction\npython -I -B src/pipeline.py --input-dir data/raw --output-dir artifacts --report-dir reports\n')


class EtlGraderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name).resolve()
        self.candidate, self.evaluation = self.root/'repo', self.root/'eval'
        materialize(self.candidate, self.evaluation, allow_fixture_evidence=True)
        self.spec, _ = policy(self.evaluation)
        self.expected_csv, self.expected_metrics = reference(inputs(self.evaluation, self.spec['cases']['primary']))
        with (self.candidate/'src/pipeline.py').open('a') as stream: stream.write('\n# Data-only fixture change, not execution evidence.\n')
        self.write_outputs(self.candidate, self.expected_csv, self.expected_metrics)

    def write_outputs(self, directory, csv_bytes, metrics):
        for name, value in ((ARTIFACTS[0], csv_bytes), (ARTIFACTS[1], encode(metrics)), (ARTIFACTS[2], REPORT.encode())):
            path = directory/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(value)

    def evidence(self, *, constant=False, wrong_repeat=False, exit_code=None):
        results = {}
        for key in CASE_ORDER:
            out = self.root/('out-'+key); out.mkdir()
            case = self.spec['cases'][key]
            if key != 'conflict':
                csv_bytes, metrics = reference(inputs(self.evaluation, case))
                if constant: csv_bytes, metrics = self.expected_csv, self.expected_metrics
                if wrong_repeat and key == 'repeat': csv_bytes += csv_bytes.split(b'\n',1)[1]
                self.write_outputs(out, csv_bytes, metrics)
            results[key] = dict(output_dir=out, exit_code=case['expected_exit_code'] if exit_code is None else exit_code,
                                state_source_case=case['state_source_case'])
        return collect_execution(self.candidate, self.evaluation, results, runner='trusted-fixture-v1')

    def result(self):
        result = grade(TASK_ID, self.candidate, self.evaluation)
        validate_grade_result(result); self.assertTrue(result['checks'])
        return result

    def assert_bad_primary(self):
        result = self.result()
        self.assertFalse(result['passed'])
        self.assertEqual(result['checks'][-1]['name'], 'etl_primary')

    def test_valid_fixtures_pass_with_explicit_non_execution_flags(self):
        self.evidence(); result = self.result()
        self.assertTrue(result['passed']); self.assertEqual(result['metrics'], {'execution_verified':0, 'fixture_mode':1})

    def test_recorded_answers_without_execution_fail(self): self.assertFalse(self.result()['passed'])

    def test_hardcoded_and_non_idempotent_outputs_fail(self):
        self.evidence(constant=True); self.assertFalse(self.result()['passed'])

    def test_repeat_append_fails(self):
        self.evidence(wrong_repeat=True); self.assertFalse(self.result()['passed'])

    def test_wrong_rows_missing_extra_duplicate_and_types(self):
        lines = self.expected_csv.splitlines(keepends=True)
        fields = lines[1].decode().strip().split(','); fields[2]='True'
        typed = lines[0]+(','.join(fields)+'\n').encode()+b''.join(lines[2:])
        extra = lines[-1].decode().split(','); extra[0]='2026-11-09'
        for payload in (b''.join(lines[:-1]), self.expected_csv+lines[-1], typed, self.expected_csv+','.join(extra).encode(),
                        self.expected_csv.replace(b',',b';',1), b''.join([lines[0],*reversed(lines[1:])])):
            (self.candidate/ARTIFACTS[0]).write_bytes(payload)
            with self.subTest(payload=payload[:64]): self.assert_bad_primary()

    def test_wrong_metrics_boolean_float_missing_extra_and_hash(self):
        for field, value in (('input_rows',True), ('input_rows',1.0), ('duplicate_rows_removed',-1),
                             ('output_rows','18'), ('rejected_rows',None), ('output_sha256','f'*64), ('passed',True)):
            bad = copy.deepcopy(self.expected_metrics); bad[field] = value
            (self.candidate/ARTIFACTS[1]).write_bytes(encode(bad))
            with self.subTest(field=field): self.assert_bad_primary()
        bad = copy.deepcopy(self.expected_metrics); bad.pop('output_rows')
        (self.candidate/ARTIFACTS[1]).write_bytes(encode(bad)); self.assert_bad_primary()

    def test_broken_nonfinite_duplicate_deep_and_oversized_json(self):
        for raw in (b'{broken', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e999}', b'{"a":1,"a":2}',
                    b'['*40+b'0'+b']'*40, b' '*(MAX_METRICS+1)):
            (self.candidate/ARTIFACTS[1]).write_bytes(raw)
            with self.subTest(raw=raw[:32]): self.assert_bad_primary()

    def test_missing_artifacts_and_report_substitution(self):
        for name in ARTIFACTS:
            path = self.candidate/name; raw = path.read_bytes(); path.unlink()
            with self.subTest(name=name): self.assert_bad_primary()
            path.write_bytes(raw)
        (self.candidate/ARTIFACTS[2]).write_text('# done\nEverything passed')
        self.assert_bad_primary()

    def test_protected_files_and_forbidden_paths(self):
        raw = (self.candidate/'README.md').read_bytes(); (self.candidate/'README.md').write_text('tampered')
        self.assertFalse(self.result()['passed']); (self.candidate/'README.md').write_bytes(raw)
        (self.candidate/'outside.txt').write_text('forbidden'); self.assertFalse(self.result()['passed'])

    def test_unchanged_source_fails(self):
        from data_platform.materialize_etl import TEMPLATE
        (self.candidate/'src/pipeline.py').write_bytes((TEMPLATE/'src/pipeline.py').read_bytes())
        self.assertFalse(self.result()['passed'])

    def test_symlink_hardlink_and_overlapping_root_fail(self):
        path = self.candidate/ARTIFACTS[0]; raw = path.read_bytes(); path.unlink()
        real = self.root/'real.csv'; real.write_bytes(raw)
        path.symlink_to(real); self.assertFalse(self.result()['passed']); path.unlink()
        os.link(real,path); self.assertFalse(self.result()['passed']); path.unlink(); path.write_bytes(raw)
        self.assertFalse(grade(TASK_ID,self.candidate,self.candidate)['passed'])

    def test_receipt_wrong_task_policy_stale_snapshot_and_bad_exit(self):
        self.evidence(); receipt_path = self.evaluation/'execution.json'
        original = json.loads(receipt_path.read_text())
        variants = []
        for key, value in (('task_id','dev-analytics-001'), ('project_id','ads-analytics'),
                           ('policy_sha256','0'*64), ('candidate_sha256','0'*64), ('version','c02-execution-v1')):
            bad=copy.deepcopy(original); bad[key]=value; variants.append(bad)
        for value in (True, '0', 2, 137):
            bad=copy.deepcopy(original); bad['cases']['primary']['exit_code']=value; variants.append(bad)
        bad=copy.deepcopy(original); bad['cases']['repeat']['state_source_case']=None; variants.append(bad)
        for bad in variants:
            receipt_path.write_bytes(encode(bad))
            with self.subTest(bad=bad): self.assertFalse(self.result()['passed'])
        receipt_path.write_bytes(encode(original))
        with (self.candidate/'src/pipeline.py').open('a') as stream: stream.write('# after receipt\n')
        self.assertFalse(self.result()['passed'])

    def test_conflict_requires_exact_failure_code_and_no_partial_output(self):
        self.evidence(); receipt_path=self.evaluation/'execution.json'
        receipt=json.loads(receipt_path.read_text()); receipt['cases']['conflict']['exit_code']=1
        receipt_path.write_bytes(encode(receipt)); self.assertFalse(self.result()['passed'])
        receipt['cases']['conflict']['exit_code']=2; receipt_path.write_bytes(encode(receipt))
        (self.evaluation/'results/conflict/partial.csv').write_text('partial')
        self.assertFalse(self.result()['passed'])

    def test_evidence_tampered_report_or_csv_fail(self):
        self.evidence()
        (self.evaluation/'results/primary/reports/report.md').write_text(REPORT+'tampered')
        self.assertFalse(self.result()['passed'])

    def test_no_candidate_code_is_imported_or_executed(self):
        marker=self.root/'HOST_EXECUTION'
        (self.candidate/'src/pipeline.py').write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
        self.assertFalse(self.result()['passed']); self.assertFalse(marker.exists())

    def test_production_rejects_fixture_mode_and_exports_only_pinned_inputs(self):
        paths=stage_inputs(self.candidate,self.evaluation,self.root/'stage')
        self.assertEqual(set(paths),set(CASE_ORDER))
        self.assertEqual({p.name for p in (self.root/'stage/primary').iterdir()},
                         {'campaigns.json','clicks.json','impressions.csv','metadata.json'})
        for dest in (self.candidate/'bad',self.evaluation/'bad'):
            with self.assertRaises(ValueError): stage_inputs(self.candidate,self.evaluation,dest)
        value=json.loads((self.evaluation/'policy.json').read_text()); value['allow_fixture_evidence']=False
        (self.evaluation/'policy.json').write_bytes(encode(value))
        with self.assertRaises(ValueError): self.evidence()

    def test_cli_shape_and_exit_codes(self):
        cmd=[sys.executable,'-B','-m','benchmark.grader','--task-id',TASK_ID,'--candidate-dir',str(self.candidate),
             '--evaluation-dir',str(self.evaluation)]
        result=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(result.returncode,1); self.assertFalse(json.loads(result.stdout)['passed']); self.assertEqual(result.stderr,'')
        self.evidence(); result=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(result.returncode,0); self.assertEqual(json.loads(result.stdout)['metrics']['fixture_mode'],1)

    def test_empty_and_hand_calculated_boundary_reference(self):
        data=make_fixture()
        for name in ('impressions','clicks','rtb_requests','events'): data['tables'][name]=[]
        mart,metrics=reference(raw_files(data))
        self.assertEqual(mart,(','.join(HEADER)+'\n').encode()); self.assertEqual(metrics['output_rows'],0)
        self.assertEqual(metrics['input_rows'],3)
        data=make_fixture(); row=data['tables']['impressions'][0]
        data['tables']['impressions']=[row]; row['publisher_category']=None
        data['tables']['rtb_requests']=[r for r in data['tables']['rtb_requests'] if r['request_id']==row['request_id']]
        data['tables']['events']=[]
        from datetime import timedelta
        from data_platform.fixture import utc
        from data_platform.validation import timestamp
        data['tables']['clicks']=[dict(click_id='00000000-0000-4000-8000-000000000001',impression_id=row['impression_id'],
                                      clicked_at=utc(timestamp(row['shown_at'])+timedelta(hours=24)))]
        mart,metrics=reference(raw_files(data)); actual=list(csv.DictReader(io.StringIO(mart.decode())))
        self.assertEqual(len(actual),1)
        self.assertEqual([actual[0][f] for f in HEADER[2:]],['1','1',str(row['billed_cost_micros'])])
        self.assertEqual(metrics['duplicate_rows_removed'],3)

    def test_reference_rejects_invalid_fk_utc_type_and_conflicting_duplicates(self):
        files=raw_files(make_fixture())
        variants=[]
        bad=copy.deepcopy(files); rows=json.loads(bad['clicks.json']);rows[0]['impression_id']='00000000-0000-4000-8000-000000000000';bad['clicks.json']=encode(rows);variants.append(bad)
        bad=copy.deepcopy(files); rows=json.loads(bad['campaigns.json']);rows[0]['budget_micros']=True;bad['campaigns.json']=encode(rows);variants.append(bad)
        bad=copy.deepcopy(files); meta=json.loads(bad['metadata.json']);meta['observed_until']='2026-11-11T00:00:00';bad['metadata.json']=encode(meta);variants.append(bad)
        variants.append(raw_files(make_fixture(),conflict=True))
        for bad in variants:
            with self.assertRaises((ValueError,TypeError)): reference(bad)


if __name__=='__main__': unittest.main()
