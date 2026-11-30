from pathlib import Path
import subprocess
import sys
import unittest

from scripts.check_pr_role import ROLE_AUTHORS, assigned_role


class PrRoleTests(unittest.TestCase):
    def test_each_author_can_use_only_their_role(self):
        for role, author in ROLE_AUTHORS.items():
            for candidate_role in ROLE_AUTHORS:
                with self.subTest(author=author, branch_role=candidate_role):
                    if role == candidate_role:
                        self.assertEqual(assigned_role(author, role + '/task'), role)
                    else:
                        with self.assertRaises(ValueError):
                            assigned_role(author, candidate_role + '/task')

    def test_login_is_case_insensitive(self):
        self.assertEqual(assigned_role('FLIDWSWS', 'b/B01-platform'), 'b')

    def test_unknown_or_misspelled_author_cannot_claim_a_role(self):
        for author in ('outsider', 'flidwsw', '', 'flidwsws[bot]'):
            for role in ROLE_AUTHORS:
                with self.subTest(author=author, role=role):
                    with self.assertRaises(ValueError):
                        assigned_role(author, role + '/task')

    def test_unknown_or_empty_branch_is_rejected(self):
        for branch in ('', 'main', 'a/', 'A/task', 'other/task', 'chore/unrelated'):
            with self.subTest(branch=branch):
                with self.assertRaises(ValueError):
                    assigned_role('kannekikent', branch)

    def test_bootstrap_exception_is_coordinator_only(self):
        self.assertEqual(assigned_role('kannekikent', 'chore/INIT-01-bootstrap'), 'coord')
        for author in ('lit-kostyan', 'flidwsws', 'duckl1ngg', 'outsider'):
            with self.subTest(author=author):
                with self.assertRaises(ValueError):
                    assigned_role(author, 'chore/INIT-01-bootstrap')

    def test_cli_outputs_only_validated_role(self):
        script = Path(__file__).resolve().parents[1] / 'scripts/check_pr_role.py'
        for author, branch, expected_code, output in (
                ('flidwsws', 'b/B01-platform', 0, 'b\n'),
                ('duckl1ngg', 'c/C01-data', 0, 'c\n'),
                ('lit-kostyan', 'coord/task', 1, ''),
                ('outsider', 'a/$(echo injected)', 1, '')):
            with self.subTest(author=author, branch=branch):
                result = subprocess.run([sys.executable, str(script), '--author', author,
                                         '--branch', branch], text=True, capture_output=True)
                self.assertEqual(result.returncode, expected_code, result.stderr)
                self.assertEqual(result.stdout, output)


if __name__ == '__main__':
    unittest.main()
