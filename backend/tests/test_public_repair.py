import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from contracts.types import ToolCall
from failure_diagnostics import DIRECTORY, MAX_RECORD_BYTES, FailureDiagnostics
from project_flow import ETL, FLOWS, ML, PIPELINE
from public_command import command_failure
from sandbox import Execution
from workspace import PUBLIC_TESTS, WorkspaceTools


SECRET = "synthetic-private-exception-message"
ASSERTION = """FAIL: test_counts_delivered_rows (test_analysis.AnalysisSmokeTests.test_counts_delivered_rows)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/candidate/tests/test_analysis.py", line 14, in test_counts_delivered_rows
    self.assertEqual(analysis.analyze(data)["impressions"], 3)
AssertionError: 2 != 3

----------------------------------------------------------------------
Ran 2 tests in 0.001s
FAILED (failures=1)
"""


class PublicRepairTests(TestCase):
    def test_public_unittest_reports_bounded_numeric_mismatch(self):
        box = Mock()
        box.execute.return_value = Execution(1, ASSERTION + SECRET, {})
        tools = WorkspaceTools(Path("/candidate"), ("src/",), box)
        result = tools.call(ToolCall("run_command", {
            "argv": ["python", *PUBLIC_TESTS], "cwd": ".", "timeout_s": 30,
        }))
        self.assertFalse(result.ok)
        self.assertEqual(result.data, {"error": "command_failed", "exit_code": 1,
                         "command_stage": "unittest", "failure_category": "public_assertion",
                         "exception_type": "AssertionError", "public_diagnostic": {
                             "visibility": "public", "test_path": "tests/test_analysis.py",
                             "test_name": "test_counts_delivered_rows", "expected": 3, "actual": 2}})
        self.assertNotIn(SECRET, str(result))

    def test_unrelated_test_paths_and_forged_scalar_pairs_are_not_disclosed(self):
        for changed in (
            ASSERTION.replace("2 != 3", f"'{SECRET}' != 3"),
            ASSERTION.replace("2 != 3", "1000001 != 3"),
            ASSERTION.replace("2 != 3", "2 != 4"),
            ASSERTION.replace("2 != 3", "2 != 3: " + SECRET),
            ASSERTION.replace("AnalysisSmokeTests", "PrivateTests"),
            ASSERTION.replace("/candidate/tests/test_analysis.py", "/mnt/private/test_analysis.py"),
            ASSERTION.replace("line 14", "line 170000"),
        ):
            with self.subTest(changed=changed):
                result = command_failure(changed, project_id="ads-analytics", stage="unittest", exit_code=1)
                self.assertNotIn("actual", result.get("public_diagnostic", {}))
                self.assertNotIn(SECRET, str(result))
                self.assertNotIn("/mnt/private", str(result))
        result = command_failure(ASSERTION, project_id="ads-analytics", stage="analyzer", exit_code=1)
        self.assertNotIn("public_diagnostic", result)

    def test_pipeline_reports_innermost_public_source_and_fixed_import_hint(self):
        box = Mock()
        box.execute_etl.return_value = Execution(1,
            f'Traceback (most recent call last):\n  File "/candidate/src/pipeline.py", line 4, in <module>\n'
            f'  File "/candidate/src/normalize.py", line 7, in normalize\n'
            f'  File "/private/labels.py", line 420, in module\nModuleNotFoundError: {SECRET}\n', {})
        tools = WorkspaceTools(Path("/candidate"), FLOWS[ETL].roots, box, project_id=ETL)
        result = tools.call(ToolCall("run_command", {"argv": ["python", *PIPELINE], "cwd": ".", "timeout_s": 30}))
        self.assertEqual(result.data, {"error": "command_failed", "exit_code": 1,
                         "command_stage": "pipeline", "failure_category": "python_import",
                         "exception_type": "ModuleNotFoundError", "path": "src/normalize.py", "line": 7})
        self.assertIn("Isolated Python", result.text)
        self.assertNotIn(SECRET, str(result))
        self.assertNotIn("/private", str(result))

    def test_no_traceback_still_reports_failing_pipeline_exit(self):
        result = command_failure(SECRET, project_id=ETL, stage="pipeline", exit_code=2)
        self.assertEqual(result, {"exit_code": 2, "command_stage": "pipeline", "failure_category": "nonzero_exit"})

    def test_diff_includes_edited_added_and_removed_sources_without_file_content(self):
        state = Path(self.enterContext(TemporaryDirectory())).resolve()
        baseline, candidate = state / "base", state / "candidate"
        for root in (baseline, candidate):
            (root / "src/nested").mkdir(parents=True)
            (root / "src/unchanged.py").write_text("pass\n")
        (baseline / "src/features.py").write_text("x = 0\n")
        (candidate / "src/features.py").write_text(f"x = 1\n# {SECRET}\n")
        (baseline / "src/removable.py").write_text("pass\n")
        (candidate / "src/nested/new.py").write_text("pass\n")
        (candidate / "src/untrusted path.py").write_text(SECRET)
        (candidate / "src/test_protected.py").write_text(SECRET)
        (candidate / "src/large.py").write_text("#x\n" * 10_000)
        (candidate / "src/linked.py").symlink_to(baseline / "src/features.py")
        task, run = uuid4(), uuid4()
        FailureDiagnostics(ML).save(state, task, run, "gate_failed", checkout=baseline, candidate=candidate)
        raw = (state / DIRECTORY / f"unverified-{run}.json").read_bytes()
        self.assertLessEqual(len(raw), MAX_RECORD_BYTES)
        self.assertNotIn(SECRET.encode(), raw)
        self.assertNotIn(b"untrusted path", raw)
        diff = json.loads(raw)["unverified_diff"]
        files = {file["path"]: file for file in diff["files"]}
        self.assertEqual(diff["omitted_files"], 1)
        self.assertEqual(set(files), {"src/features.py", "src/nested/new.py", "src/removable.py",
                                     "src/large.py", "src/linked.py"})
        self.assertEqual([files[path]["hunks"][0]["op"] for path in
                          ("src/features.py", "src/nested/new.py", "src/removable.py")],
                         ["replace", "insert", "delete"])
        self.assertTrue(files["src/large.py"]["omitted"])
        self.assertTrue(files["src/linked.py"]["omitted"])
