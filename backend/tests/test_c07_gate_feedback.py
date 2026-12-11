"""Regression tests at the trusted grader-to-GatePort boundary."""

from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from benchmark.ml_feedback import PUBLIC_ML_LABELS
from gate import TrustedGate
from project_flow import ANALYTICS, ETL, FLOWS, ML


PRIVATE = "private case and expected value"


class C07GateFeedbackTests(TestCase):
    def run_gate(self, checks, *, project=ML, code=1, passed=False):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        candidate, evaluation = root / "candidate", root / "evaluator"
        candidate.mkdir()
        evaluation.mkdir()
        flow = FLOWS[project]
        policy = {"allow_fixture_evidence": False, "baseline": {}, "task_id": flow.task_id}
        execution = {"private_case": PRIVATE}
        grade = {"passed": passed, "checks": checks, "metrics": {PRIVATE: 7}}
        gate = TrustedGate(candidate, evaluation, root, flow.roots, Mock(), Mock(), project_id=project)
        with patch("gate.candidate_digest", return_value="a" * 64), patch("gate.snapshot"), \
                patch("gate.changed_paths", return_value=("src/main.py",)), \
                patch("gate.read_json", side_effect=lambda _, name: execution if name == "execution.json" else policy), \
                patch("gate.read_bytes"), patch("gate.validate_metrics"), patch("gate.validate_report"), \
                patch("gate.etl_policy", return_value=(policy, "policy-sha")), \
                patch("benchmark.ml_protocol.policy", return_value=(policy, "policy-sha")), \
                patch("gate.stage_inputs", return_value={}), patch.object(gate, "_etl_cases"), \
                patch.object(gate, "_analytics_cases"), patch("gate.execute_cases", return_value=({}, [])), \
                patch("gate.collect_execution", return_value=execution), \
                patch("gate.capture", return_value=(code, json.dumps(grade).encode())), \
                patch("gate.validate_evidence") as validator:
            receipt = gate.check()
        self.assertNotIn(PRIVATE, json.dumps(asdict(receipt)))
        return receipt, gate.latest, validator

    def test_exact_c07_allowlist_and_old_named_evidence_check(self):
        self.assertEqual(len(PUBLIC_ML_LABELS), 8)
        cases = [(name, PRIVATE, name) for name in PUBLIC_ML_LABELS]
        cases.append(("primary_execution", "ml_invalid_execution_evidence", "ml_invalid_execution_evidence"))
        for name, detail, expected in cases:
            with self.subTest(name=name):
                receipt, latest, validator = self.run_gate([{"name": name, "passed": False, "detail": detail}])
                self.assertEqual([(c.name, c.detail) for c in receipt.checks], [(expected, PUBLIC_ML_LABELS[expected])])
                self.assertFalse(receipt.passed)
                self.assertEqual(receipt.metrics, {})
                self.assertIsNone(latest)
                validator.assert_not_called()

    def test_only_first_failure_and_bool_schema_allow_feedback(self):
        for checks in (
            [],
            [{"name": "unknown_private_stage", "passed": False, "detail": "ml_metrics_mismatch " + PRIVATE},
             {"name": "ml_prediction_consistency", "passed": False, "detail": PRIVATE}],
            [{"name": "ml_metrics_mismatch", "passed": 0, "detail": PRIVATE}],
        ):
            receipt, latest, _ = self.run_gate(checks)
            self.assertEqual(receipt.checks[0].name, "trusted_verification")
            self.assertIsNone(latest)

    def test_legacy_families_never_use_ml_categories(self):
        for project, legacy, fallback in ((ANALYTICS, "reference_metrics", "metrics_schema"),
                                          (ETL, "etl_idempotent_order_independent", "execution")):
            with self.subTest(project=project):
                receipt, _, _ = self.run_gate([{"name": legacy, "passed": False, "detail": "ml_metrics_mismatch"}],
                                              project=project)
                self.assertEqual(receipt.checks[0].name, fallback)

    def test_passing_grade_retains_verification_preconditions_and_public_receipt(self):
        receipt, latest, validator = self.run_gate([{"name": "ml_metrics_mismatch", "passed": True, "detail": PRIVATE}],
                                                   code=0, passed=True)
        validator.assert_called_once()
        self.assertTrue(receipt.passed)
        self.assertIsNotNone(latest)
        self.assertEqual(receipt.checks[0].name, "trusted_verification")
        self.assertEqual(receipt.metrics, {"execution_verified": 1, "fixture_mode": 0})
