"""Ownership boundaries and CLI checks using real Git history."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.check_scope import ROOTS, allowed


class OwnershipTests(unittest.TestCase):
    def test_all_owner_boundaries(self):
        for owner, roots in ROOTS.items():
            for root in roots:
                for role in (*ROOTS, 'coord'):
                    with self.subTest(owner=owner, root=root, role=role):
                        self.assertEqual(allowed(role, root + 'nested/file.py'), role == owner)
                        self.assertEqual(allowed(role, root.rstrip('/') + '_other/file.py'), role == 'coord')

    def test_shared_paths(self):
        for path in ('contracts/types.py', 'docs/ROADMAP.md', '.github/workflows/contracts.yml',
                     'scripts/check_scope.py', 'tests/test_scope.py', 'README.md', '.env.example'):
            for role in (*ROOTS, 'coord'):
                with self.subTest(path=path, role=role):
                    self.assertEqual(allowed(role, path), role == 'coord')


class ScopeCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.script = Path(__file__).resolve().parents[1] / 'scripts/check_scope.py'
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Scope Test')
        self.git('config', 'user.email', 'scope@example.invalid')
        (self.repo / 'agent_core').mkdir()
        (self.repo / 'agent_core/file.py').write_text('original\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-m', 'base')
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, text=True, capture_output=True, check=True)

    def check_scope(self, role, expected):
        result = subprocess.run([sys.executable, str(self.script), '--role', role,
                                 '--base', self.base, '--head', 'HEAD'],
                                cwd=self.repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_own_change_passes_other_roles_fail(self):
        (self.repo / 'agent_core/file.py').write_text('changed\n', encoding='utf-8')
        self.git('commit', '-am', 'change')
        self.check_scope('a', 0)
        for role in ('b', 'c', 'coord'):
            self.assertIn('agent_core/file.py', self.check_scope(role, 1))

    def test_cross_owner_rename_checks_both_paths(self):
        (self.repo / 'backend').mkdir()
        self.git('mv', 'agent_core/file.py', 'backend/file.py')
        self.git('commit', '-m', 'move')
        for role in ('a', 'b', 'c', 'coord'):
            self.check_scope(role, 1)

    def test_foreign_deletion_fails(self):
        self.git('rm', 'agent_core/file.py')
        self.git('commit', '-m', 'delete')
        self.check_scope('a', 0)
        self.check_scope('coord', 1)

    def test_unknown_role_rejected(self):
        self.check_scope('unknown', 2)


if __name__ == '__main__':
    unittest.main()
