"""Data-only trusted result fixtures. No candidate code or GigaChat is executed."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmark.execution import collect_execution, stage_inputs
from benchmark.grader import TASK_ID, grade
from benchmark.reference import reference_metrics, validate_metrics
from benchmark.safe_io import MAX_METRICS, decode_json, read_bytes
from benchmark.specs import validate_grade_result
from data_platform.fixture import encode, make_fixture
from data_platform.materialize import materialize

REPORT = ("# Fixture report\n\n## Method\nCount independent canonical rows in the source dataset.\n\n"
          "## Results\nStructured fixture metrics are provided for validator testing.\n\n"
          "## Limitations\nTrusted fixtures only: no candidate program was executed in these tests.\n\n"
          "## Reproduction\npython -I -B src/analyze.py --input data/smoke.json --output-dir reports\n")


class GraderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.candidate, self.evaluation = self.root/'candidate', self.root/'evaluation'
        materialize(self.candidate, self.evaluation, allow_fixture_evidence=True)
        self.expected = reference_metrics(json.loads((self.evaluation/'source.json').read_text()))
        # A changed source fixture, deliberately never executed by the grader/tests.
        with (self.candidate/'src/analyze.py').open('a') as stream:
            stream.write('\n# Fixture-only source change, not execution evidence.\n')
        self.write_metrics(self.expected)
        (self.candidate/'reports/report.md').write_text(REPORT)

    def write_metrics(self, metrics):
        (self.candidate/'reports/metrics.json').write_bytes(encode(metrics))

    def evidence(self, *, constant_output=False, exit_code=0, drop_zero_campaign=False):
        policy = json.loads((self.evaluation/'policy.json').read_text())
        results = {}
        for case_id, case in policy['cases'].items():
            output = self.root/('output-'+case_id)
            output.mkdir()
            data = json.loads((self.evaluation/case['input']).read_text())
            metrics = self.expected if constant_output else reference_metrics(data)
            if drop_zero_campaign and case_id == 'variant':
                metrics['campaigns'] = [r for r in metrics['campaigns'] if r['impressions']]
            (output/'metrics.json').write_bytes(encode(metrics))
            (output/'report.md').write_text(REPORT)
            results[case_id] = dict(exit_code=exit_code, output_dir=output)
        return collect_execution(self.candidate, self.evaluation, results, runner='trusted-fixture-v1')

    def result(self):
        result = grade(TASK_ID, self.candidate, self.evaluation)
        validate_grade_result(result)
        self.assertTrue(result['checks'])
        return result

    def test_valid_artifact_fixtures_pass_but_are_not_execution(self):
        self.evidence()
        result = self.result()
        self.assertTrue(result['passed'])
        self.assertEqual(result['metrics'], {'execution_verified': 0, 'fixture_mode': 1})

    def test_recorded_answers_without_execution_fail(self):
        result = self.result()
        self.assertFalse(result['passed'])
        self.assertEqual(result['checks'][-1]['name'], 'execution')

    def test_constant_hardcoded_outputs_fail_controlled_inputs(self):
        self.evidence(constant_output=True)
        self.assertFalse(self.result()['passed'])

    def test_controlled_zero_campaign_must_not_be_omitted(self):
        self.evidence(drop_zero_campaign=True)
        self.assertFalse(self.result()['passed'])

    def test_campaign_order_and_ctr_tolerance(self):
        self.expected['campaigns'].reverse()
        self.expected['ctr'] += 0.5e-12
        self.write_metrics(self.expected)
        self.evidence()
        self.assertTrue(self.result()['passed'])

    def test_candidate_cannot_supply_trusted_receipt(self):
        (self.candidate/'reports/execution.json').write_text('{"passed":true,"runner":"b03-sandbox-v1"}')
        self.assertFalse(self.result()['passed'])

    def test_collector_requires_all_cases_and_external_output_roots(self):
        with self.assertRaises(ValueError):
            collect_execution(self.candidate, self.evaluation, {}, runner='trusted-fixture-v1')
        policy = json.loads((self.evaluation/'policy.json').read_text())
        results = {key:dict(exit_code=0, output_dir=self.candidate/'reports') for key in policy['cases']}
        with self.assertRaises(ValueError):
            collect_execution(self.candidate, self.evaluation, results, runner='trusted-fixture-v1')

    def test_staging_exports_only_inputs_outside_private_storage(self):
        paths = stage_inputs(self.candidate, self.evaluation, self.root/'staging')
        self.assertEqual(set(paths), {'primary', 'variant', 'empty'})
        self.assertEqual({p.name for p in (self.root/'staging').iterdir()},
                         {'primary.json', 'variant.json', 'empty.json'})
        for bad in (self.candidate/'staging', self.evaluation/'staging'):
            with self.assertRaises(ValueError):
                stage_inputs(self.candidate, self.evaluation, bad)

    def test_fixture_evidence_rejected_by_production_policy(self):
        self.evidence()
        policy = json.loads((self.evaluation/'policy.json').read_text())
        policy['allow_fixture_evidence'] = False
        (self.evaluation/'policy.json').write_bytes(encode(policy))
        self.assertFalse(self.result()['passed'])

    def test_wrong_ctr(self):
        self.expected['ctr'] += .01
        self.write_metrics(self.expected)
        self.assertFalse(self.result()['passed'])

    def test_wrong_consistent_counters_still_fail_reference(self):
        row = next(r for r in self.expected['campaigns'] if r['clicks'])
        row['clicks'] -= 1
        row['ctr'] = row['clicks']/row['impressions']
        self.expected['clicks'] -= 1
        self.expected['ctr'] = self.expected['clicks']/self.expected['impressions']
        self.write_metrics(self.expected)
        self.assertFalse(self.result()['passed'])

    def test_missing_and_duplicate_campaigns(self):
        for mode in ('missing', 'duplicate', 'extra'):
            bad = copy.deepcopy(self.expected)
            if mode == 'missing': bad['campaigns'].pop()
            elif mode == 'duplicate': bad['campaigns'].append(copy.deepcopy(bad['campaigns'][0]))
            else: bad['campaigns'].append(dict(campaign_id='unexpected', impressions=0, clicks=0, ctr=None,
                                               missing_publisher_category=0))
            self.write_metrics(bad)
            with self.subTest(mode=mode): self.assertFalse(self.result()['passed'])

    def test_boolean_float_negative_counter(self):
        for field in ('impressions', 'clicks', 'missing_publisher_category'):
            for value in (True, 1.0, -1, '120', None):
                bad = copy.deepcopy(self.expected); bad[field] = value
                self.write_metrics(bad)
                with self.subTest(field=field, value=value): self.assertFalse(self.result()['passed'])

    def test_zero_denominator_and_no_impression_campaigns(self):
        data = make_fixture()
        for name in ('impressions', 'rtb_requests', 'clicks', 'events'): data['tables'][name] = []
        expected = reference_metrics(data)
        self.assertIsNone(expected['ctr'])
        self.assertEqual(len(expected['campaigns']), 3)
        self.assertTrue(all(r['ctr'] is None and r['clicks'] == 0 for r in expected['campaigns']))
        validate_metrics(expected)
        expected['campaigns'][0]['ctr'] = 0.
        with self.assertRaises(ValueError): validate_metrics(expected)

    def test_known_reference_by_hand_including_24_hour_boundary(self):
        data = make_fixture()
        rows = data['tables']['impressions'][:2]
        data['tables']['impressions'] = rows
        requests = {r['request_id'] for r in rows}
        data['tables']['rtb_requests'] = [r for r in data['tables']['rtb_requests'] if r['request_id'] in requests]
        data['tables']['events'] = []
        rows[0]['publisher_category'] = None; rows[1]['publisher_category'] = 'news'
        from data_platform.fixture import utc
        from data_platform.validation import timestamp
        from datetime import timedelta
        data['tables']['clicks'] = [dict(click_id='00000000-0000-4000-8000-000000000001',
                                       impression_id=rows[0]['impression_id'],
                                       clicked_at=utc(timestamp(rows[0]['shown_at'])+timedelta(hours=24)))]
        expected = reference_metrics(data)
        self.assertEqual({k:v for k,v in expected.items() if k != 'campaigns'},
                         dict(impressions=2, clicks=1, ctr=.5, missing_publisher_category=1))
        self.assertTrue(any(row['ctr'] is None for row in expected['campaigns']))

    def test_missing_artifacts_and_fields(self):
        for filename in ('metrics.json', 'report.md'):
            path = self.candidate/'reports'/filename
            content = path.read_bytes(); path.unlink()
            with self.subTest(file=filename): self.assertFalse(self.result()['passed'])
            path.write_bytes(content)
        bad = copy.deepcopy(self.expected); bad.pop('missing_publisher_category')
        self.write_metrics(bad)
        self.assertFalse(self.result()['passed'])

    def test_broken_nonfinite_duplicate_deep_and_oversized_json(self):
        for raw in (b'{broken', b'{"x": NaN}', b'{"x": Infinity}', b'{"x": -Infinity}',
                    b'{"x": 1e999}', b'{"x":1,"x":2}', b'[ '*40+b'0'+b'] '*40,
                    b' '* (MAX_METRICS+1)):
            (self.candidate/'reports/metrics.json').write_bytes(raw)
            with self.subTest(prefix=raw[:32]): self.assertFalse(self.result()['passed'])

    def test_ctr_boolean_and_unknown_fields(self):
        for key, value in (('ctr', True), ('passed', True)):
            bad = copy.deepcopy(self.expected); bad[key] = value
            self.write_metrics(bad)
            with self.subTest(key=key): self.assertFalse(self.result()['passed'])

    def test_report_empty_missing_sections(self):
        (self.candidate/'reports/report.md').write_text('# Done\nEverything is correct.')
        self.assertFalse(self.result()['passed'])

    def test_forbidden_path_protected_deletion_and_no_code_change(self):
        readme = self.candidate/'README.md'
        raw = readme.read_bytes(); readme.unlink()
        self.assertFalse(self.result()['passed'])

        readme.write_bytes(raw)
        extra = self.candidate/'outside.txt'; extra.write_text('forbidden')
        self.assertFalse(self.result()['passed']); extra.unlink()
        from data_platform.materialize import TEMPLATE
        (self.candidate/'src/analyze.py').write_bytes((TEMPLATE/'src/analyze.py').read_bytes())
        self.assertFalse(self.result()['passed'])

    def test_protected_executable_mode_change(self):
        (self.candidate/'README.md').chmod(0o755)
        self.assertFalse(self.result()['passed'])

    def test_symlinks_directories_and_hardlinks_rejected(self):
        metrics = self.candidate/'reports/metrics.json'
        raw = metrics.read_bytes(); metrics.unlink()
        target = self.root/'real.json'; target.write_bytes(raw)
        for mode in ('symlink', 'directory', 'hardlink'):
            if mode == 'symlink': metrics.symlink_to(target)
            elif mode == 'directory': metrics.mkdir()
            else: os.link(target, metrics)
            with self.subTest(mode=mode): self.assertFalse(self.result()['passed'])
            if mode == 'directory': metrics.rmdir()
            else: metrics.unlink()
        metrics.write_bytes(raw)
        (self.candidate/'src/symlink').symlink_to(self.root, target_is_directory=True)
        self.assertFalse(self.result()['passed'])

    def test_symlink_root_parent_and_overlapping_evaluation(self):
        alias = self.root/'alias'; alias.symlink_to(self.candidate, target_is_directory=True)
        self.assertFalse(grade(TASK_ID, alias, self.evaluation)['passed'])
        self.assertFalse(grade(TASK_ID, self.candidate, self.candidate)['passed'])
        self.assertFalse(grade(TASK_ID, self.candidate, self.candidate/'reports')['passed'])

    def test_source_mutation_stale_snapshot_and_bad_execution(self):
        self.evidence()
        src = self.candidate/'src/analyze.py'
        with src.open('a') as stream: stream.write('# changed after receipt\n')
        self.assertFalse(self.result()['passed'])
        source = self.evaluation/'source.json'; source.write_bytes(b'{}')
        self.assertFalse(self.result()['passed'])

    def test_failed_execution_and_tampered_result(self):
        self.evidence(exit_code=1)
        self.assertFalse(self.result()['passed'])
        receipt = json.loads((self.evaluation/'execution.json').read_text())
        for case in receipt['cases'].values(): case['exit_code'] = 0
        (self.evaluation/'execution.json').write_bytes(encode(receipt))
        (self.evaluation/'results/primary/metrics.json').write_bytes(b'{}')
        self.assertFalse(self.result()['passed'])

    def test_unknown_task_and_no_host_execution(self):
        self.assertFalse(grade('final-secret', self.candidate, self.evaluation)['passed'])
        marker = self.root/'SHOULD_NOT_EXIST'
        (self.candidate/'src/analyze.py').write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
        self.assertFalse(self.result()['passed'])
        self.assertFalse(marker.exists())

    def test_cli_json_only_and_failure_exit(self):
        command = [sys.executable, '-B', '-m', 'benchmark.grader', '--task-id', TASK_ID,
                   '--candidate-dir', str(self.candidate), '--evaluation-dir', str(self.evaluation)]
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(json.loads(run.stdout)['passed'])
        self.assertEqual(run.stderr, '')
        self.evidence()
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0)
        self.assertTrue(json.loads(run.stdout)['passed'])
        self.assertEqual(json.loads(run.stdout)['metrics']['fixture_mode'], 1)
        self.assertEqual(run.stderr, '')

    def test_empty_checks_fail_contract(self):
        with self.assertRaises(ValueError):
            validate_grade_result(dict(passed=True, checks=[], metrics={}))

    def test_traversal_special_file_and_duplicate_reader(self):
        for path in ('../evaluation/source.json', '/etc/passwd', 'reports//metrics.json', 'reports/./metrics.json'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                read_bytes(self.candidate, path, 100)
        if hasattr(os, 'mkfifo'):
            fifo = self.candidate/'reports/fifo'; os.mkfifo(fifo)
            with self.assertRaises(ValueError): read_bytes(self.candidate, 'reports/fifo', 100)
        with self.assertRaises(ValueError): decode_json(b'{"a":1,"a":2}')


if __name__ == '__main__':
    unittest.main()
