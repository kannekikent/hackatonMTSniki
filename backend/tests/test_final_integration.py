"""Public contract and fail-closed regressions. Private C06 data is operator-supplied."""

from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from benchmark.final_execution import argv_for, phases
from benchmark.safe_io import sha256
from contracts.types import Check, GateReceipt, ToolCall
from final_gate import validate_final_evidence
from final_runner import IMAGE_ID, execute_phase, phase_artifacts
from final_tasks import final_tasks
from gate import prepare_final_artifacts
from project_flow import FLOWS, flow_for
from workspace import WorkspaceTools, command_plan


class FinalIntegrationTests(TestCase):
    def test_all_task_contracts_use_existing_roles_and_fixed_public_commands(self):
        for task_id, spec in final_tasks().items():
            with self.subTest(task=task_id):
                flow = flow_for(task_id)
                self.assertEqual(flow.role, FLOWS[spec["project_id"]].role)
                self.assertEqual(flow.artifacts, tuple(spec["artifacts"]))
                for phase, command in zip(phases(task_id), spec["commands"], strict=True):
                    self.assertEqual(command_plan(command, ".", task_id), (tuple(argv_for(spec, phase)), phase))
                    with self.assertRaises(ValueError):
                        command_plan([*command[:-1], "/private/path"], ".", task_id)
                port = WorkspaceTools(Path("/candidate"), flow.roots, Mock(), project_id=task_id)
                for path in ("README.md", "task.json", "data/smoke.json", "tests/test_public.py", ".git/config"):
                    self.assertFalse(port.call(ToolCall("write_file", {"path": path, "content": "x"})).ok)

    def test_trusted_warm_state_is_copied_before_run_and_error_outputs_are_scoped(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        projection = root / "projection"
        projection.mkdir()
        spec = final_tasks()["final-etl-005"]
        outputs = {"artifacts/checkpoint.json": b"seed"}
        observed = []

        class Box:
            @contextmanager
            def output_volume(self, guard):
                yield "keeper", "private-volume"

            def _execute(self, candidate, argv, mounts, deadline, guard, *, audit=None):
                observed.append((argv, mounts, deadline))
                if audit is None:
                    assert (candidate / "artifacts/checkpoint.json").read_bytes() == b"seed"
                    return 0, ""
                audit["image_id"] = "sha256:" + "a" * 64
                return 2, "private output"

            def _read_output(self, keeper, script, paths, mode, *, limit, guard):
                assert mode == "c06" and set(paths) == set(outputs)
                return outputs

        code, _, files, audit = execute_phase(Box(), spec, "run", projection, root, outputs, 2, lambda: None)
        self.assertEqual(code, 2)
        self.assertEqual(files, outputs)
        self.assertIsNotNone(IMAGE_ID.fullmatch(audit["image_id"]))
        self.assertEqual(observed[1][0], tuple(argv_for(spec, "run")))
        self.assertEqual([entry[2] for entry in observed], [10, 30])

    def test_fixture_missing_phase_and_replayed_task_fail_publication(self):
        task = "final-ml-003"
        grade = {"passed": True, "checks": [{"name": "trusted", "passed": True, "detail": ""}],
                 "metrics": {"execution_verified": 1, "fixture_mode": 0}}
        evidence = {"version": "c06-execution-v1", "runner": "c06-docker-v1",
                    "candidate_sha256": "snapshot", "policy_sha256": "policy", "task_id": task,
                    "cases": {"primary": {"phase_order": ["train", "predict"]}}}
        with patch("final_gate.snapshot", return_value={"sha256": "snapshot"}):
            validate_final_evidence(grade, evidence, Path("/candidate"), task, "policy")
            for changes in ({"runner": "trusted-fixture-v1"}, {"task_id": "final-ml-004"},
                            {"policy_sha256": "unrelated"}, {"candidate_sha256": "old"},
                            {"cases": {"primary": {"phase_order": ["train"]}}}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    validate_final_evidence(grade, evidence | changes, Path("/candidate"), task, "policy")

    def test_public_artifacts_do_not_expose_private_cases_and_grade(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        spec = final_tasks()["final-analytics-001"]
        flow = flow_for(spec["task_id"])
        frozen = root / "frozen"
        (frozen / "reports").mkdir(parents=True)
        for name in flow.artifacts:
            (frozen / name).write_bytes(b"synthetic output")
        digest = "d" * 64
        receipt = GateReceipt("receipt", digest, (Check("trusted_verification", True),),
                              {"execution_verified": 1, "fixture_mode": 0})
        names = phase_artifacts(spec, "run")
        execution = {"cases": {"primary": {"phases": {"run": {
            "files": dict.fromkeys(names, sha256(b"synthetic output")),
        }}}, "private-case-canary": {"private": True}}}
        approved = SimpleNamespace(execution=execution, grader={"private-grade-canary": 1},
                                   frozen=frozen, receipt=receipt)
        gate = SimpleNamespace(flow=flow, area=root, policy_hash="registered")
        _, _, files = prepare_final_artifacts(gate, approved, digest, "verified-commit", "base", b"diff",
                                              {"task_id": "task", "run_id": "run"}, lambda: None)
        proof = next(content for name, _, content in files if name == "grader.json")
        self.assertNotIn(b"canary", proof)
        self.assertEqual(set(json.loads(proof)["artifact_sha256"]), flow.publication_names - {"grader.json"})
        private = root / "c06-evidence.json"
        self.assertIn(b"private-case-canary", private.read_bytes())
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        (frozen / "reports/report.md").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "artifact mismatch"):
            prepare_final_artifacts(gate, approved, digest, "verified-commit", "base", b"diff", {}, lambda: None)
