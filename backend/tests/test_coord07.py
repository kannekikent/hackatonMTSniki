"""Reproduce the observed failure without running a generated candidate."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import time
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

from agent_process import ToolProxy
from benchmark.grader import TASK_ID
from contracts.types import Status, Task, ToolCall
from controller import real_tick
from failure_diagnostics import DIRECTORY, MAX_RECORD_BYTES, MAX_RECORDS, RETENTION_SECONDS, prune
from sandbox import DockerSandbox, Execution, ExecutionLimit, SandboxError
from worker import Job
from workspace import ANALYZE, PROJECT_ID, WorkspaceTools


SECRET = "synthetic-token-must-never-be-persisted"
ROOTS = ("src/", "reports/")


class Coord07Tests(TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.sandbox = Mock()
        self.port = WorkspaceTools(self.state, ROOTS, self.sandbox)

    def command(self, **args):
        return ToolCall("run_command", {"argv": ["python", "-I", "-B", *ANALYZE],
                                        "cwd": ".", "timeout_s": 45} | args)

    def test_unsupported_cwd_reports_root_requirement_and_never_calls_sandbox(self):
        result = self.port.call(self.command(cwd="src"))
        self.assertFalse(result.ok)
        self.assertEqual(result.data, {"error": "unsupported_cwd", "expected_cwd": "."})
        self.sandbox.execute.assert_not_called()
        self.sandbox.execute.return_value = Execution(0, "public run", {})
        self.assertTrue(self.port.call(self.command()).ok)
        self.assertEqual(self.sandbox.execute.call_args.args[1][-1], "/outputs/tool")

    def test_error_categories_are_public_and_execution_exit_is_retained(self):
        self.assertEqual(self.port.call(self.command(argv=[{}])).data, {"error": "invalid_arguments"})
        self.assertEqual(self.port.call(self.command(argv=["python", SECRET])).data,
                         {"error": "unsupported_command"})
        self.sandbox.execute.return_value = Execution(
            1, f'  File "src/analyze.py", line 91\nSyntaxError: {SECRET}', {},
        )
        failed = self.port.call(self.command())
        self.assertEqual(failed.data, {"error": "command_failed", "exit_code": 1,
                                       "exception_type": "SyntaxError", "path": "src/analyze.py", "line": 91,
                                       "command_stage": "analyzer", "failure_category": "invalid_python"})
        self.assertNotIn(SECRET, str(failed))
        for internal, public in (("timeout", "command_timeout"), ("output_limit", "command_output_limit"),
                                 ("docker_exec_failed", "artifacts_unavailable"), (SECRET, "execution_unavailable")):
            self.sandbox.execute.side_effect = SandboxError(internal)
            result = self.port.call(self.command())
            self.assertEqual(result.data, {"error": public})
            self.assertNotIn(SECRET, str(result))

    def test_sandbox_releases_container_reader_and_volume_on_execution_failure(self):
        sandbox = object.__new__(DockerSandbox)
        sandbox.owner = "mts.platform.sandbox.owner=synthetic-test"
        sandbox.checked = Mock()
        sandbox.call = Mock(side_effect=ExecutionLimit("timeout"))
        sandbox.remove = Mock()
        with self.assertRaises(ExecutionLimit):
            sandbox.execute(self.state, ("python", "-I", "-B", "src/analyze.py"), case="tool")
        removed = [call.args for call in sandbox.remove.call_args_list]
        self.assertCountEqual([kind for kind, _ in removed], ["container", "container", "volume"])
        self.assertTrue(any(name.endswith("-reader") for _, name in removed))

    def test_failed_adapter_round_trip_records_only_unverified_evidence_before_cleanup(self):
        run_id = uuid4()
        task = Task(str(uuid4()), "t", SECRET, PROJECT_ID, ROOTS, ())
        job = Job(run_id, uuid4(), task, "a" * 40)
        area = self.state / f"run-{run_id}"
        checkout, candidate, evaluation = area / "commit", area / "candidate", area / "evaluation"
        for root in (checkout, candidate):
            (root / "src").mkdir(parents=True)
            (root / "src/analyze.py").write_text("pass\n", encoding="utf-8")
        evaluation.mkdir()
        private_file = evaluation / "policy.json"
        private_file.write_text(SECRET, encoding="utf-8")
        # The real C02 gate checks candidate policy and missing artifacts. The
        # independent execution/grader must not be reached in this failure.
        from benchmark.safe_io import snapshot
        private_file.write_text(json.dumps({
            "allow_fixture_evidence": False, "baseline": snapshot(candidate), "task_id": TASK_ID,
            "private": SECRET,
        }), encoding="utf-8")

        rejected = self.command(cwd="src")
        unsupported = self.command(argv=["python", SECRET])
        messages = [
            {"action": "emit", "kind": "error", "message": SECRET,
             "data": {"name": "run_command", "code": "root_cwd_required", "args": SECRET}},
            {"action": "tool", "request": {"name": "write_file", "args": {
                "path": "src/analyze.py", "content": f"# {SECRET}\npass\n",
            }}},
            {"action": "tool", "request": {"name": rejected.name, "args": rejected.args}},
            {"action": "tool", "request": {"name": unsupported.name, "args": unsupported.args}},
            {"action": "gate"},
            {"action": "outcome", "result": {
                "succeeded": False, "role": "analyst", "receipt_id": None, "report_path": None,
                "error": "gate_failed", "raw": SECRET,
            }},
        ]
        queue = MagicMock()
        queue.claim.return_value = job
        queue.renew.return_value = False
        queue.db.execute.return_value.fetchone.return_value = {
            "base_commit_sha": job.base_commit_sha, "allowed_paths": ROOTS,
        }
        queue.finish_failure.return_value = Status.FAILED
        process = Mock()
        process.poll.return_value = 0
        with patch("controller.subprocess.Popen", return_value=process), \
                patch("controller.agent_messages", return_value=iter(messages)), \
                patch("controller.clone_candidate", return_value=(area, checkout, candidate, evaluation)), \
                patch("controller.send") as send, patch("controller.publish") as publish, \
                patch("controller.append_event") as append_event:
            self.assertTrue(real_tick(queue, self.state, self.sandbox, Event(), Path("unused"), 60))

        envelopes = [call.args[1] for call in send.call_args_list]
        with patch("agent_process.rpc", return_value=envelopes[3]):
            self.assertEqual(ToolProxy().call(rejected).data["error"], "unsupported_cwd")
        self.assertEqual(envelopes[5]["checks"][0]["name"], "artifacts")
        self.assertFalse(envelopes[5]["checks"][0]["passed"])
        self.assertEqual(append_event.call_args.args[-1], {"name": "run_command", "error": "root_cwd_required"})
        queue.finish_failure.assert_called_once_with(job, "gate_failed")
        publish.assert_not_called()
        self.sandbox.execute.assert_not_called()
        self.assertFalse(area.exists())

        evidence = self.state / DIRECTORY / f"unverified-{run_id}.json"
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        self.assertEqual(evidence.parent.stat().st_mode & 0o777, 0o700)
        raw = evidence.read_text(encoding="ascii")
        self.assertLessEqual(len(raw.encode()), MAX_RECORD_BYTES)
        self.assertNotIn(SECRET, raw)
        self.assertNotIn(str(self.state), raw)
        record = json.loads(raw)
        self.assertEqual((record["status"], record["task_id"], record["run_id"], record["error"]),
                         ("UNVERIFIED", task.task_id, str(run_id), "gate_failed"))
        self.assertEqual(record["negative_checks"], ["artifacts"])
        self.assertEqual(record["tools"][0], {
            "name": "run_command", "error": "root_cwd_required", "stage": "agent_preflight", "ok": False,
        })
        self.assertEqual(record["tools"][2]["error"], "unsupported_cwd")
        self.assertEqual(record["tools"][2]["args"]["cwd"], "src")
        self.assertNotIn("argv", record["tools"][3]["args"])
        self.assertEqual(record["unverified_diff"]["files"][0]["path"], "src/analyze.py")
        self.assertNotIn("receipt_id", record)

    def test_retention_enforces_age_and_count_without_touching_other_files(self):
        root = self.state / DIRECTORY
        root.mkdir(mode=0o700)
        now = time()
        expired = root / f"unverified-{uuid4()}.json"
        expired.touch()
        os.utime(expired, (now - RETENTION_SECONDS - 1,) * 2)
        unrelated = root / "operator-notes.txt"
        unrelated.touch()
        for i in range(MAX_RECORDS + 2):
            fresh = root / f"unverified-{uuid4()}.json"
            fresh.touch()
            os.utime(fresh, (now + i,) * 2)
        prune(self.state, now=now)
        self.assertFalse(expired.exists())
        self.assertEqual(len(list(root.glob("unverified-*.json"))), MAX_RECORDS)
        prune(self.state, purge=True)
        self.assertEqual(list(root.iterdir()), [unrelated])
