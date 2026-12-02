import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmark.safe_io import snapshot
from data_platform.fixture import FIXTURE
from data_platform.materialize import ROOT, materialize


class MaterializationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/private/tmp' if sys.platform == 'darwin' else None)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_two_materializations_same_base_sha_and_allowlist(self):
        a = materialize(self.root/'a', self.root/'eval-a')
        b = materialize(self.root/'b', self.root/'eval-b')
        self.assertEqual(a, b)
        files = snapshot(self.root/'a')['files']
        self.assertEqual(set(files), {'README.md', 'src/analyze.py', 'data/smoke.json',
                                     'schemas/advertising.json', 'tests/test_analysis.py'})
        self.assertEqual((self.root/'a/data/smoke.json').read_bytes(), FIXTURE.read_bytes())
        policy = json.loads((self.root/'eval-a/policy.json').read_text())
        self.assertFalse(policy['allow_fixture_evidence'])
        self.assertEqual(set(policy['cases']), {'primary', 'variant', 'empty'})
        self.assertEqual(subprocess.check_output(['git', 'status', '--porcelain'], cwd=self.root/'a'), b'')

    def test_no_nested_git_existing_or_overlapping_storage(self):
        for candidate, evaluation in ((ROOT/'nested-c02', self.root/'eval'),
                                      (self.root/'a', self.root/'a'), (self.root/'a', self.root/'a/eval')):
            with self.subTest(candidate=candidate), self.assertRaises((ValueError, OSError)):
                materialize(candidate, evaluation)
        materialize(self.root/'a', self.root/'eval')
        with self.assertRaises(ValueError):
            materialize(self.root/'a', self.root/'other')
        self.assertFalse((ROOT/'nested-c02').exists())

    def test_trusted_baseline_cli_works_and_is_intentionally_incomplete(self):
        # Execute only the immutable, authored template, never a modified candidate.
        template = ROOT/'data_platform/projects/ads-analytics/template'
        out = self.root/'baseline-output'
        subprocess.run([sys.executable, '-I', '-B', str(template/'src/analyze.py'),
                        '--input', str(FIXTURE), '--output-dir', str(out)], check=True)
        self.assertEqual(json.loads((out/'metrics.json').read_text()), {'impressions': 120})
        self.assertIn('Baseline covers volume only', (out/'report.md').read_text())
        subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(template/'tests'), '-v'],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


if __name__ == '__main__':
    unittest.main()
