import copy
import json
import unittest
from dataclasses import asdict
from pathlib import Path

from benchmark.specs import (ROOT, load_catalog, relative_path, runtime_task,
                             validate_catalog, validate_grade_result)


class SpecificationTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()

    def test_public_catalog_and_three_roles(self):
        validate_catalog(self.catalog)
        self.assertEqual(len(self.catalog["tasks"]), 3)
        self.assertEqual({t["expected_role"] for t in self.catalog["tasks"]}, {"analyst", "engineer", "ml_engineer"})

    def test_task_projection_matches_canonical_contract(self):
        for entry in self.catalog["tasks"]:
            task = runtime_task(entry, "00000000-0000-4000-8000-000000000001")
            self.assertEqual(set(asdict(task)), {"task_id", "title", "description", "project_id", "allowed_paths", "acceptance"})
            self.assertNotIn("expected_role", asdict(task))
            self.assertNotIn("eval_id", asdict(task))
        with self.assertRaises(ValueError):
            runtime_task(self.catalog["tasks"][0], "dev-analytics-001")

    def test_bad_catalogs_fail(self):
        variants = []
        c = copy.deepcopy(self.catalog); c["tasks"] = []; variants.append(c)
        c = copy.deepcopy(self.catalog); c["tasks"].append(c["tasks"][0]); variants.append(c)
        for key, value in (("phase", "final"), ("status", "ready"), ("expected_role", "engineer"),
                           ("expected_artifacts", []), ("verification", {"method": "", "checks": []})):
            c = copy.deepcopy(self.catalog); c["tasks"][0][key] = value; variants.append(c)
        for key, value in (("allowed_paths", ["tests/"]), ("acceptance", []), ("title", "")):
            c = copy.deepcopy(self.catalog); c["tasks"][0]["task"][key] = value; variants.append(c)
        for c in variants:
            with self.subTest(c=c), self.assertRaises(ValueError):
                validate_catalog(c)

    def test_unsafe_metadata_paths_rejected(self):
        for path in ("/tmp/a", "../secret", "src/../tests/", "src//file", "./src/a", "C:/a",
                     "src\\a", "src/.git/config", "src/\x00", "src/\n"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                relative_path(path)
        self.assertEqual(relative_path("reports/report.md"), "reports/report.md")
        self.assertEqual(relative_path("src/", directory=True), "src/")

    def test_evaluation_policy_separates_trust_domains(self):
        policy = json.loads((ROOT / "benchmark/evaluation_policy.json").read_text())
        self.assertEqual(policy["private_storage"], "external_to_repository_and_agent_workspace")
        self.assertTrue(policy["freeze_before_tuning"])
        self.assertFalse(policy["final_reuse_after_tuning"])
        self.assertGreaterEqual(policy["final_minimum_tasks"], 15)
        self.assertFalse(policy["grader"]["executes_candidate_on_host"])
        self.assertFalse(set(policy["candidate_mounts"]) & set(policy["forbidden_candidate_mounts"]))
        # A convention check only; actual filesystem isolation is B's C04 integration duty.
        public = ROOT / "benchmark/tasks"
        self.assertEqual({p.name for p in public.iterdir()}, {"dev.json"})
        for entry in self.catalog["tasks"]:
            self.assertEqual(entry["phase"], "dev")

    def test_grade_wire_shape_and_empty_checks_fail_closed(self):
        validate_grade_result({"passed": False, "checks": [], "metrics": {}})
        with self.assertRaises(ValueError):
            validate_grade_result({"passed": True, "checks": [], "metrics": {}})
        valid = {"passed": True, "checks": [{"name": "schema", "passed": True, "detail": "ok"}],
                 "metrics": {"rows": 120}}
        validate_grade_result(valid)
        bad = copy.deepcopy(valid); bad["checks"][0]["passed"] = False
        with self.assertRaises(ValueError):
            validate_grade_result(bad)
        for value in (float("nan"), float("inf"), True, "0.9", None):
            bad = copy.deepcopy(valid); bad["metrics"]["auc"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_grade_result(bad)

    def test_untrusted_or_duplicate_grade_fields_rejected(self):
        result = {"passed": True, "checks": [{"name": "x", "passed": True, "detail": "ok"}], "metrics": {}}
        result["checks"].append(copy.deepcopy(result["checks"][0]))
        with self.assertRaises(ValueError):
            validate_grade_result(result)
        result["checks"].pop(); result["receipt_id"] = "candidate-supplied"
        with self.assertRaises(ValueError):
            validate_grade_result(result)


if __name__ == "__main__":
    unittest.main()
