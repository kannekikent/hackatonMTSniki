import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmark.etl_protocol import CASE_ORDER, inputs, policy
from benchmark.etl_reference import reference
from benchmark.safe_io import snapshot
from data_platform.materialize import ROOT
from data_platform.materialize_etl import TEMPLATE, materialize


class EtlProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name).resolve()

    def test_materialization_is_reproducible_and_exactly_allowlisted(self):
        first = materialize(self.root/'repo', self.root/'eval')
        second = materialize(self.root/'other', self.root/'other-eval')
        self.assertEqual(first, second)
        manifest = json.loads((ROOT/'data_platform/projects/ads-etl/project.json').read_text(encoding='utf-8'))
        self.assertEqual(set(snapshot(self.root/'repo')['files']), set(manifest['planned_files']))
        p, _ = policy(self.root/'eval')
        self.assertEqual(p['case_order'], list(CASE_ORDER)); self.assertFalse(p['allow_fixture_evidence'])
        for key in CASE_ORDER: inputs(self.root/'eval', p['cases'][key])
        third = materialize(self.root/'seed-repo', self.root/'seed-eval', challenge_seed=20261205)
        other_policy, _ = policy(self.root/'seed-eval')
        self.assertEqual(first, third)  # Only private controls change, never the agent baseline.
        self.assertNotEqual(p['cases']['variant']['input_sha256'], other_policy['cases']['variant']['input_sha256'])
        self.assertFalse(subprocess.check_output(['git', 'status', '--porcelain'], cwd=self.root/'repo'))

    def test_authored_baseline_executes_with_two_deliberate_defects(self):
        # This is our immutable authored baseline, not an agent-modified candidate.
        materialize(self.root/'repo', self.root/'eval')
        self.assertEqual((self.root/'repo/src/pipeline.py').read_bytes(), (TEMPLATE/'src/pipeline.py').read_bytes())
        command = [sys.executable, '-I', '-B', str(self.root/'repo/src/pipeline.py'), '--input-dir',
                   str(self.root/'repo/data/raw'), '--output-dir', str(self.root/'out/artifacts'),
                   '--report-dir', str(self.root/'out/reports')]
        subprocess.run(command, check=True, capture_output=True)
        target = self.root/'out/artifacts/daily_campaign.csv'; first = target.read_bytes()
        p, _ = policy(self.root/'eval'); expected, _ = reference(inputs(self.root/'eval', p['cases']['primary']))
        self.assertNotEqual(first, expected)  # Duplicates are deliberately counted.
        subprocess.run(command, check=True, capture_output=True)
        self.assertNotEqual(first, target.read_bytes())  # Baseline appends on repeat.
        subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(self.root/'repo/tests'), '-v'],
                       check=True, capture_output=True)
        conflict = self.root/'eval/inputs/conflict'
        command[command.index('--input-dir')+1] = str(conflict)
        command[command.index('--output-dir')+1] = str(self.root/'invalid/artifacts')
        command[command.index('--report-dir')+1] = str(self.root/'invalid/reports')
        run = subprocess.run(command, capture_output=True)
        self.assertEqual(run.returncode, 2); self.assertFalse((self.root/'invalid').exists())

    def test_no_nested_git_or_existing_destination(self):
        with self.assertRaises(ValueError): materialize(ROOT/'not-allowed-c03', self.root/'eval')
        materialize(self.root/'repo', self.root/'eval')
        with self.assertRaises(ValueError): materialize(self.root/'repo', self.root/'eval2')


if __name__ == '__main__': unittest.main()
