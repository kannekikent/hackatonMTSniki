"""Targeted COORD-04 regression probes; fixtures never touch component source."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci_expect_failure import main as expect_failure
from scripts.ci_frontend import validate_tap

ROOT = Path(__file__).resolve().parents[1]
BASH = str(Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/bin/bash.exe') if os.name == 'nt' else 'bash'
GOOD_TAP = 'TAP version 13\nok 1 - fixture\n1..1\n# tests 1\n# pass 1\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n'


class CiPolicyTests(unittest.TestCase):
    def test_strict_tap_valid(self):
        self.assertEqual(validate_tap(GOOD_TAP)['pass'], 1)

    def test_strict_tap_rejects_missing_duplicate_or_false_summaries(self):
        bad = [GOOD_TAP.replace('# fail 0\n', ''), GOOD_TAP + '# tests 1\n',
               GOOD_TAP.replace('# fail 0', '# fail 1'), GOOD_TAP.replace('# cancelled 0', '# cancelled 1'),
               GOOD_TAP.replace('# skipped 0', '# skipped 1'), GOOD_TAP.replace('# todo 0', '# todo 1'),
               GOOD_TAP.replace('# pass 1', '# pass 2'), GOOD_TAP.replace('ok 1', 'not ok 1'),
               GOOD_TAP + 'Bail out!\n', GOOD_TAP.replace('TAP version 13\n', '')]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_tap(value)

    def test_negative_probe_requires_exact_failure_and_reason(self):
        prefix = ['fixture', '--exit-code', '2', '--contains', 'expected marker', '--', sys.executable, '-c']
        expect_failure(prefix + ['import sys; print("expected marker"); sys.exit(2)'])
        for source in ['print("expected marker")', 'import sys; print("expected marker"); sys.exit(1)',
                       'import sys; print("unrelated failure"); sys.exit(2)']:
            with self.subTest(source=source), self.assertRaises(SystemExit):
                expect_failure(prefix + [source])

    def test_launch_error_and_timeout_are_not_successful_negative_probes(self):
        for error in (OSError('missing binary'), subprocess.TimeoutExpired('fixture', 120)):
            with self.subTest(error=type(error)), patch('scripts.ci_expect_failure.subprocess.run', side_effect=error), self.assertRaises(SystemExit):
                expect_failure(['fixture', '--exit-code', '1', '--contains', 'marker', '--', 'fixture'])

    def test_missing_postgres_suite_fails_for_b02_without_compat_input(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'backend/tests').mkdir(parents=True)
            (root / 'backend/migrate.py').touch()
            script = root / 'probe.sh'
            script.write_bytes((ROOT / 'scripts/ci_postgres.sh').read_bytes().replace(b'\r\n', b'\n'))
            env = dict(os.environ, INTEGRATION_REF='')
            result = subprocess.run([BASH, script.as_posix()], cwd=root, env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Required B02 PostgreSQL suite missing', result.stdout)

    def test_snapshot_is_reproducible_across_jobs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / 'repo'
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=repo, stderr=subprocess.PIPE, text=True).strip()
            git('init', '-b', 'main')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            (repo / 'base').write_text('base\n')
            git('add', 'base'); git('commit', '-m', 'base')
            source = git('rev-parse', 'HEAD')
            git('checkout', '-b', 'extra')
            (repo / 'extra').write_text('extra\n')
            git('add', 'extra'); git('commit', '-m', 'extra')
            extra = git('rev-parse', 'HEAD')
            git('remote', 'add', 'origin', repo.as_posix())
            script = root / 'snapshot.sh'
            script.write_bytes((ROOT / 'scripts/ci_snapshot.sh').read_bytes().replace(b'\r\n', b'\n'))
            env = dict(os.environ, CI_SOURCE_SHA=source, CI_BASE_SHA=source, INTEGRATION_REF=extra, ADDITIONAL_REF='')
            snapshots = []
            for _ in range(2):
                git('checkout', '--detach', source)
                result = subprocess.run([BASH, script.as_posix()], cwd=repo, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                snapshots.append(git('rev-parse', 'HEAD'))
            self.assertEqual(snapshots[0], snapshots[1])
