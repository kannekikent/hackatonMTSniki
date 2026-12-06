from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from benchmark.etl_protocol import CASE_ORDER, PROJECT_ID, TASK_ID
from controller import verify_project_publication
from contracts.types import GateReceipt
from gate import TrustedGate, validate_evidence
from project_flow import FLOWS, PIPELINE, etl_command
from sandbox import ETL_FILES, DockerSandbox, Execution, SandboxError
from workspace import command_plan
from worker import supported_engineer


class EtlTests(TestCase):
    def test_only_the_public_pipeline_maps_to_fixed_mount_arguments(self):
        self.assertEqual(command_plan(["python", "-I", "-B", *PIPELINE], ".", PROJECT_ID),
                         (etl_command("data/raw"), "tool"))
        for argv in (["sh", "-c", "echo test"], ["python", "src/other.py"],
                     ["python", *PIPELINE[:-1], "/tmp/result"]):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                command_plan(argv, ".", PROJECT_ID)

    def test_repeat_requires_explicit_same_output_state(self):
        sandbox = object.__new__(DockerSandbox)
        with self.assertRaisesRegex(SandboxError, "invalid_case_input"):
            sandbox.execute_etl(Path("/candidate"), etl_command("/inputs/repeat"),
                                case="repeat", source=Path("/staged/repeat"))
        with self.assertRaisesRegex(SandboxError, "invalid_case_input"):
            sandbox.execute_etl(Path("/candidate"), etl_command("/inputs/conflict"),
                                case="conflict", source=Path("/staged/conflict"), volume=("reader", "volume"))

    def test_order_and_primary_snapshot_precedes_repeat(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        calls = []

        class Box:
            @contextmanager
            def output_volume(self, guard):
                yield "shared-keeper", "shared-tmpfs"

            def execute_etl(self, candidate, argv, *, case, source, volume, guard):
                calls.append((case, volume))
                if case == "repeat":
                    primary = root / "output-primary" / "artifacts/daily_campaign.csv"
                    assert primary.read_bytes() == b"primary"
                files = {} if case == "conflict" else {name: case.encode() for name in ETL_FILES}
                return Execution(2 if case == "conflict" else 0, "", files)

        cases = {case: {"argv": list(etl_command(f"/inputs/{case}")),
                        "expected_exit_code": 2 if case == "conflict" else 0}
                 for case in CASE_ORDER}
        gate = TrustedGate(root, root, root, FLOWS[PROJECT_ID].roots, Box(), lambda: None, project_id=PROJECT_ID)
        results = gate._etl_cases(root, {"cases": cases}, {case: f"/staged/{case}" for case in CASE_ORDER}, root)
        self.assertEqual([case for case, _ in calls], list(CASE_ORDER))
        self.assertEqual(calls[0][1], calls[1][1])
        self.assertIsNotNone(calls[0][1])
        self.assertTrue(all(volume is None for _, volume in calls[2:]))
        self.assertEqual(results["repeat"]["state_source_case"], "primary")
        self.assertEqual(results["conflict"]["exit_code"], 2)

    def test_evidence_from_another_task_policy_or_candidate_cannot_be_used(self):
        grade = {"passed": True, "checks": [{"name": "real", "passed": True, "detail": ""}],
                 "metrics": {"execution_verified": 1, "fixture_mode": 0}}
        cases = {case: {"exit_code": 2 if case == "conflict" else 0,
                        "state_source_case": "primary" if case == "repeat" else None,
                        "files": {} if case == "conflict" else dict.fromkeys(ETL_FILES, "hash")}
                 for case in CASE_ORDER}
        receipt = {"version": "c03-execution-v1", "task_id": TASK_ID, "project_id": PROJECT_ID,
                   "policy_sha256": "pinned-policy", "candidate_sha256": "frozen",
                   "runner": "b03-sandbox-v1", "case_order": list(CASE_ORDER), "cases": cases}
        with patch("gate.snapshot", return_value={"sha256": "frozen"}):
            def verify(evidence, policy="pinned-policy"):
                validate_evidence(grade, evidence, Path("/candidate"), project_id=PROJECT_ID, policy_hash=policy)

            verify(receipt)
            for tampered in ({"task_id": "dev-analytics-001"}, {"project_id": "ads-analytics"},
                             {"candidate_sha256": "other"}, {"policy_sha256": "other"},
                             {"case_order": list(reversed(CASE_ORDER))},
                             {"cases": cases | {"repeat": cases["repeat"] | {"state_source_case": None}}},
                             {"cases": cases | {"conflict": cases["conflict"] | {"files": {"extra": "hash"}}}}):
                with self.subTest(tampered=tampered), self.assertRaises(ValueError):
                    verify(receipt | tampered)

    def test_publication_requires_platform_task_and_run_binding(self):
        job = SimpleNamespace(task=SimpleNamespace(task_id="task-one"), run_id="run-one")
        receipt = GateReceipt("receipt", "digest", ())
        proof = {"task_id": "task-one", "run_id": "run-one", "receipt_id": "receipt",
                 "candidate_sha256": "digest", "commit_sha": "commit",
                 "execution": {"task_id": TASK_ID, "project_id": PROJECT_ID}}
        verify_project_publication(proof, job, receipt, "commit")
        for forged in ({"task_id": "task-two"}, {"run_id": "run-two"}, {"commit_sha": "other"},
                       {"execution": []}, {"candidate_sha256": "other"}):
            with self.subTest(forged=forged), self.assertRaisesRegex(ValueError, "publication_run_mismatch"):
                verify_project_publication(proof | forged, job, receipt, "commit")

    def test_profile_preflight_does_not_send_credentials_to_agent(self):
        with patch("sandbox.capture", Mock(return_value=(1, b""))) as capture:
            self.assertFalse(supported_engineer(Path("/python"), Path("/platform")))
            argv, = capture.call_args.args
            self.assertIn("project_profile('ads-etl')", argv[-1])
            self.assertEqual(set(capture.call_args.kwargs["env"]), {"PATH", "PYTHONPATH"})
