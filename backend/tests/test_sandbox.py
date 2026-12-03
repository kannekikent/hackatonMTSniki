"""Tests for the controller boundaries that do not require Docker or model credentials."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from contracts.types import AgentOutcome, Role, ToolCall
from controller import RunGuard, RunInterrupted
from gate import AnalyticsGate, changed_paths, prepare_publication, validate_evidence
from sandbox import SandboxError, bind
from worker import LostLease
from workspace import ANALYZE, WorkspaceTools, command_plan


class ToolPortTests(TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temp).resolve() / "candidate"
        self.root.mkdir()
        (self.root / "src").mkdir()
        (self.root / "README.md").write_text("protected")
        self.canary = Path(self.temp) / "outside.txt"
        self.canary.write_text("outside")
        self.box = Mock()
        self.port = WorkspaceTools(self.root, ("src/", "reports/"), self.box)

    def test_allowed_write_and_read(self):
        written = self.port.call(ToolCall("write_file", {"path": "src/analysis.py", "content": "print(1)"}))
        self.assertTrue(written.ok)
        self.assertEqual(self.port.call(ToolCall("read_file", {"path": "src/analysis.py"})).text, "print(1)")

    def test_write_rejects_protected_paths_traversal_and_rooted_paths(self):
        for path in ("README.md", "data/smoke.json", "schemas/schema.json", "tests/test_analysis.py",
                     "src/test_protected.py", "src/.git/config", "src/../README.md", str(self.canary)):
            with self.subTest(path=path):
                self.assertFalse(self.port.call(ToolCall("write_file", {"path": path, "content": "new"})).ok)
        self.assertFalse(self.port.call(ToolCall("read_file", {"path": "../outside.txt"})).ok)
        self.assertEqual((self.root / "README.md").read_text(), "protected")
        self.assertEqual(self.canary.read_text(), "outside")

    def test_symlink_cannot_read_or_write_external_file(self):
        (self.root / "src/link").symlink_to(self.canary)
        self.assertFalse(self.port.call(ToolCall("read_file", {"path": "src/link"})).ok)
        self.assertFalse(self.port.call(ToolCall("write_file", {"path": "src/link", "content": "bad"})).ok)
        self.assertEqual(self.canary.read_text(), "outside")

    def test_command_is_fixed_and_never_uses_docker_or_a_shell(self):
        self.assertEqual(command_plan(["python", "-B", *ANALYZE], "."), (
            ("python", "-I", "-B", *ANALYZE[:-1], "/outputs/tool"), "tool"))
        for argv in (["sh", "-c", "echo unsafe"], ["docker", "ps"],
                     ["python", "-c", "print(1)"], ["python", "src/analyze.py", "--help"]):
            result = self.port.call(ToolCall("run_command", {"argv": argv, "cwd": ".", "timeout_s": 1}))
            self.assertFalse(result.ok)
        self.box.execute.assert_not_called()
        with self.assertRaises(SandboxError):
            bind(self.root / "bad,path", "/candidate")


class GateTests(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        (self.candidate / "src").mkdir()
        (self.candidate / "src/analyze.py").write_text("candidate")
        self.gate = AnalyticsGate(self.candidate, self.root / "policy", self.root, ("src/", "reports/"),
                                  Mock(), lambda: None)

    def test_protected_changes_and_missing_artifacts_fail_policy(self):
        baseline = {"files": {"src/analyze.py": "base"}, "modes": {"src/analyze.py": 0o644}}
        files = {"src/analyze.py": "candidate", "reports/report.md": "report", "reports/metrics.json": "metrics"}
        for path in ("reports/metrics.json", "reports/report.md"):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "candidate_policy"):
                    changed_paths({"files": {k: v for k, v in files.items() if k != path}, "modes": {}},
                                  baseline, self.gate.roots)
        files["src/.git/config"] = "metadata"
        with self.assertRaisesRegex(ValueError, "candidate_policy"):
            changed_paths({"files": files, "modes": {}}, baseline, self.gate.roots)

    def test_model_success_alone_does_not_publish(self):
        outcome = AgentOutcome(True, Role.ANALYST, "invented", "reports/report.md")
        with self.assertRaisesRegex(ValueError, "trusted_gate_required"):
            prepare_publication(self.gate, self.root / "commit", "base", outcome, lambda: None)

    def test_wrong_digest_fixture_mode_and_nonzero_execution_fail(self):
        grade = {"passed": True, "checks": [{"name": "real", "passed": True, "detail": ""}],
                 "metrics": {"execution_verified": 1, "fixture_mode": 0}}
        cases = {name: {"exit_code": 0} for name in ("primary", "variant", "empty")}
        receipt = {"runner": "b03-sandbox-v1", "candidate_sha256": "frozen", "cases": cases}
        with patch("gate.snapshot", return_value={"sha256": "frozen"}):
            validate_evidence(grade, receipt, self.candidate)
            for bad in ({"runner": "trusted-fixture-v1"}, {"candidate_sha256": "wrong"},
                        {"cases": cases | {"empty": {"exit_code": 1}}}):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "unverified_grade"):
                    validate_evidence(grade, receipt | bad, self.candidate)
            with self.assertRaisesRegex(ValueError, "unverified_grade"):
                validate_evidence(grade | {"metrics": {"execution_verified": 1, "fixture_mode": 1}},
                                  receipt, self.candidate)

    def test_guard_interrupts_cancelled_expired_and_unowned_runs(self):
        queue, job, stop = Mock(), object(), Event()
        queue.renew.return_value = True
        with self.assertRaisesRegex(RunInterrupted, "cancel_requested"):
            RunGuard(queue, job, stop, 60)()
        with self.assertRaisesRegex(RunInterrupted, "run_deadline"):
            RunGuard(queue, job, stop, -1)()
        queue.renew.side_effect = LostLease
        with self.assertRaises(LostLease):
            RunGuard(queue, job, stop, 60)()
        stop.set()
        with self.assertRaisesRegex(RunInterrupted, "worker_stopping"):
            RunGuard(queue, job, stop, 60)()
