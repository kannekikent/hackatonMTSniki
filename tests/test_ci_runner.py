"""Exercise CI failure paths rather than only testing successful discovery."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNNER = Path(__file__).resolve().parents[1] / 'scripts' / 'ci_unittest.py'


class CiRunnerTests(unittest.TestCase):
    def invoke(self, source):
        with tempfile.TemporaryDirectory() as folder:
            if source is not None:
                Path(folder, 'test_probe.py').write_text(source, encoding='utf-8')
            return subprocess.run([sys.executable, str(RUNNER), folder], capture_output=True, text=True)

    def test_empty_suite_fails(self):
        self.assertNotEqual(self.invoke(None).returncode, 0)

    def test_required_minimum_cannot_shrink_silently(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'test_probe.py').write_text('import unittest\nclass Probe(unittest.TestCase):\n def test_ok(self): pass\n')
            result = subprocess.run([sys.executable, str(RUNNER), folder, '--min-tests', '10'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Expected at least 10 tests', result.stderr)

    def test_failed_unit_test_fails(self):
        self.assertNotEqual(self.invoke('import unittest\nclass Probe(unittest.TestCase):\n def test_bad(self): self.fail("intentional fixture")\n').returncode, 0)

    def test_unit_and_postgres_partition_is_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            source = 'import unittest\nclass Probe(unittest.TestCase):\n def test_ok(self): pass\n'
            Path(folder, 'test_new_unit.py').write_text(source)
            Path(folder, 'test_postgres_new.py').write_text(source)
            for options in (['--exclude-pattern', 'test_postgres*.py'], ['--pattern', 'test_postgres*.py']):
                result = subprocess.run([sys.executable, str(RUNNER), folder, *options], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Ran 1 test', result.stderr)

    def test_skipped_dependency_fails(self):
        result = self.invoke('import unittest\nclass Probe(unittest.TestCase):\n @unittest.skip("missing SDK")\n def test_sdk(self): pass\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('skipped tests', result.stderr)

    def test_missing_import_fails(self):
        self.assertNotEqual(self.invoke('import nonexistent_coord02_dependency\n').returncode, 0)

    def test_external_network_is_blocked(self):
        result = self.invoke('import socket, unittest\nclass Probe(unittest.TestCase):\n def test_network(self):\n  with socket.socket() as sock: sock.connect(("192.0.2.1", 443))\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('External network forbidden', result.stderr)

    def test_valid_offline_suite_passes(self):
        self.assertEqual(self.invoke('import unittest\nclass Probe(unittest.TestCase):\n def test_ok(self): self.assertTrue(True)\n').returncode, 0)
