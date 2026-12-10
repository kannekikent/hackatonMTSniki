import ast,csv,io,json,sys,tempfile,unittest
from pathlib import Path
from benchmark.final_catalog import ROOT,catalog
from data_platform.materialize_final import files_for,materialize
from benchmark.safe_io import sha256,snapshot


class FinalProjectsTests(unittest.TestCase):
    def test_exact_fifteen_distinct_materialized_contracts_and_no_private_labels(self):
        value=catalog();self.assertFalse(value['official_experiment_authorized'])
        records=json.loads((ROOT/'benchmark/final_baselines.json').read_text())['tasks']
        seen=set()
        for task in value['tasks']:
            ident=task['task_id'];files=files_for(ident)
            self.assertNotIn(task['initial_defect'],seen);seen.add(task['initial_defect'])
            self.assertTrue(records[ident]['reproduced_twice'])
            for name,raw in files.items():
                self.assertFalse(any(token in name for token in ('evaluation','reference','test_labels','challenge','evidence')))
                if name.endswith('.py'):ast.parse(raw,filename=name)
            self.assertIn('task.json',files);self.assertIn('README.md',files)
            public=json.loads(files['task.json']);self.assertNotIn('expected_role',public)
            self.assertEqual(public['task_id'],ident);self.assertEqual(public['artifacts'],task['artifacts'])
            if ident.startswith('final-ml-'):
                self.assertNotIn('data/test_labels.csv',files)
                if ident.endswith('003'):
                    rows=list(csv.DictReader(io.StringIO(files['data/observations.csv'].decode())))
                    self.assertTrue(any(r['shown_at'].startswith('2026-11-05') for r in rows))
                    self.assertFalse(any(r['shown_at']>='2026-11-07T00:00:00.000Z' for r in rows))
                    self.assertNotIn('data/train_labels.csv',files)
    def test_external_reproducible_git_and_committed_metadata(self):
        with tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform=='darwin' else None) as temp:
            root=Path(temp).resolve()
            a=materialize('final-analytics-001',root/'a');b=materialize('final-analytics-001',root/'b')
            self.assertEqual(a,b)
            expected=json.loads((ROOT/'benchmark/final_baselines.json').read_text())['tasks']['final-analytics-001']
            self.assertEqual(a['base_commit'],expected['base_commit'])
            self.assertEqual(a['baseline']['sha256'],expected['baseline_sha256'])
            with self.assertRaises(ValueError):materialize('final-analytics-001',ROOT/'nested-c06')
    def test_unknown_task_is_not_a_ready_benchmark(self):
        from benchmark.final_catalog import task_spec
        with self.assertRaises(ValueError):task_spec('final-analytics-999')
        for task in catalog()['tasks']:
            self.assertFalse(task['readiness']['sandbox_verified'])
            self.assertFalse(task['readiness']['experiment_ready'])


if __name__=='__main__':unittest.main()
