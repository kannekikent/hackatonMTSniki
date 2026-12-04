import copy
import csv
import io
import json
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from data_platform.fixture import FIXTURE, encode, make_fixture
from data_platform.materialize import ROOT
from data_platform.materialize_ml import materialize, TEMPLATE
from data_platform.ml_data import FEATURES, views
from data_platform.ml_training import kernel, reference
from data_platform.validation import POLICY, timestamp
from benchmark.safe_io import sha256, snapshot


class MlProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name).resolve()

    def test_chronological_projection_and_target(self):
        data = make_fixture(); files = views(data)
        self.assertEqual(files, views(copy.deepcopy(data)))
        sets = []
        click_ids = {row['impression_id'] for row in data['tables']['clicks']}
        for split in ('train', 'validation', 'test'):
            rows = kernel.read_features(files[split+'_features.csv'])
            labels = kernel.read_labels(files[split+'_labels.csv'], rows)
            self.assertEqual(labels, [int(row['impression_id'] in click_ids) for row in rows])
            self.assertEqual(set(rows[0]), {'impression_id', *FEATURES})
            sets.append({row['impression_id'] for row in rows})
        self.assertFalse(sets[0] & sets[1] or sets[1] & sets[2] or sets[0] & sets[2])
        for a,b in (('train','validation'),('validation','test')):
            self.assertLessEqual(timestamp(POLICY['splits'][a]['end'])+timedelta(hours=24), timestamp(POLICY['splits'][b]['start']))
        # Changing post-impression cost/event payload cannot enter feature projection.
        changed = copy.deepcopy(data)
        for row in changed['tables']['impressions']: row['billed_cost_micros'] += 1
        self.assertEqual(files, views(changed))
        self.assertEqual(sha256(encode(data)), '2f47666738ba861ca3033db9ce9195807f663d4ebb5ba5b0c6f198f9c6f793b5')

    def test_external_materialization_reproducible_protected_inputs(self):
        a = materialize(self.root/'repo', self.root/'eval', FIXTURE)
        b = materialize(self.root/'other', self.root/'other-eval', FIXTURE)
        self.assertEqual(a,b)
        spec = json.loads((ROOT/'data_platform/projects/ads-ml/project.json').read_text())
        self.assertEqual(set(snapshot(self.root/'repo')['files']), set(spec['planned_files']))
        self.assertFalse((self.root/'repo/data/test_labels.csv').exists())
        self.assertTrue((self.root/'eval/inputs/primary/test_labels.csv').exists())
        self.assertFalse(subprocess.check_output(['git','status','--porcelain'],cwd=self.root/'repo'))
        with self.assertRaises(ValueError): materialize(ROOT/'nested-ml', self.root/'bad')
        with self.assertRaises(ValueError): materialize(self.root/'repo', self.root/'bad')

    def test_authored_baseline_runs_and_has_real_scope_defect(self):
        # Only our unchanged authored template is executed on host, never candidate code.
        materialize(self.root/'repo', self.root/'eval', FIXTURE)
        for name in ('features','learner','train','predict'):
            self.assertEqual((self.root/f'repo/src/{name}.py').read_bytes(), (TEMPLATE/f'src/{name}.py').read_bytes())
        train = [sys.executable,'-I','-B',str(self.root/'repo/src/train.py'),'--data-dir',str(self.root/'repo/data'),
                 '--output-dir',str(self.root/'out/artifacts'),'--report-dir',str(self.root/'out/reports')]
        subprocess.run(train, check=True, capture_output=True)
        model = json.loads((self.root/'out/artifacts/model.json').read_text())
        self.assertGreater(model['preprocessor_fit_rows'], model['fit_rows'])
        command = [sys.executable,'-I','-B',str(self.root/'repo/src/predict.py'),'--model',str(self.root/'out/artifacts/model.json'),
                   '--features',str(self.root/'repo/data/test_features.csv'),'--output',str(self.root/'out/predictions.csv')]
        subprocess.run(command,check=True,capture_output=True)
        predictions = (self.root/'out/predictions.csv').read_bytes()
        subprocess.run(command,check=True,capture_output=True)
        self.assertEqual(predictions,(self.root/'out/predictions.csv').read_bytes())
        subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(self.root/'repo/tests'),'-v'],check=True,capture_output=True)

    def test_reference_train_only_unknown_missing_and_edges(self):
        files = views(make_fixture())
        a = reference(files)
        self.assertEqual(a, reference(files))
        self.assertEqual(a[0]['fit_rows'],a[0]['preprocessor_fit_rows'])
        for vocab in a[0]['vocabulary'].values():
            self.assertIn('__MISSING__',vocab); self.assertIn('__UNKNOWN__',vocab)
        self.assertEqual(kernel.metrics([0,1],[0.2,0.8])['roc_auc'],1.0)
        self.assertAlmostEqual(kernel.metrics([0,1],[0.2,0.8])['log_loss'],0.2231435513142097)
        empty = copy.deepcopy(make_fixture())
        for table in ('impressions','clicks','events','rtb_requests'): empty['tables'][table]=[]
        value = reference(views(empty))
        self.assertEqual(value[3],[]); self.assertIsNone(value[2]['validation']['roc_auc'])
        row = dict(impression_id='x', hour_utc='12', **{f:'' for f in kernel.FIELDS})
        x,n = kernel.encode_rows([row],value[0]['vocabulary'])
        self.assertTrue(all(j<n for j,_ in x[0]))
        with self.assertRaises(ValueError): kernel.read_features(b'impression_id,clicked_24h\nx,1\n')
        with self.assertRaises(ValueError): kernel.read_labels(b'impression_id,clicked_24h\nx,true\n',[row])


if __name__ == '__main__': unittest.main()
