"""Offline C06 contract regressions; no evaluator or candidate execution."""
import json
import unittest

from contracts.types import ToolCall, ToolResult
from agent_core.agents.final_workflow import FinalWorkflow
from agent_core.runtime.execution import ExecutionController
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime
from contracts.types import RunContext, Task


TESTS = ["python", "-B", "-m", "unittest", "discover", "-s", "tests", "-v"]


def spec(family, number):
    project = {"analytics": "ads-analytics", "etl": "ads-etl", "ml": "ads-ml"}[family]
    roots = ["src/", "reports/"] if family == "analytics" else ["src/", "artifacts/", "reports/"]
    if family == "analytics":
        commands = [["python", "-I", "-B", "src/analyze.py", "--input", "data/smoke.json", "--output-dir", "reports"]]
        artifacts = ["reports/metrics.json", "reports/report.md"]
        sources = "src/analyze.py"
        inputs = "data/smoke.json"
    elif family == "etl":
        commands = [["python", "-I", "-B", "src/pipeline.py", "--input-dir", "data/raw", "--output-dir", "artifacts", "--report-dir", "reports"]]
        artifacts = ["reports/metrics.json", "reports/report.md", "artifacts/data.json"]
        if number == 5:
            artifacts.append("artifacts/checkpoint.json")
        sources = "src/pipeline.py"
        inputs = "data/raw/impressions.csv\ndata/raw/clicks.json\ndata/raw/campaigns.json\ndata/raw/metadata.json"
    else:
        commands = [
            ["python", "-I", "-B", "src/train.py", "--data-dir", "data", "--output-dir", "artifacts", "--report-dir", "reports"],
            ["python", "-I", "-B", "src/predict.py", "--model", "artifacts/model.json", "--features", "data/test_features.csv", "--output", "artifacts/predictions.csv"],
        ]
        artifacts = ["reports/metrics.json", "reports/report.md", "artifacts/model.json",
                     "artifacts/feature_manifest.json", "artifacts/predictions.csv"]
        sources = "src/features.py\nsrc/learner.py\nsrc/train.py\nsrc/predict.py"
        if number == 3:
            sources += "\nsrc/prepare.py"
            inputs = "data/observations.csv\ndata/test_features.csv\ndata/split_manifest.json"
        else:
            inputs = "data/train_features.csv\ndata/train_labels.csv\ndata/validation_features.csv\ndata/validation_labels.csv\ndata/test_features.csv\ndata/split_manifest.json"
    task = {"task_id": f"final-{family}-{number:03}", "project_id": project,
            "allowed_paths": roots, "protected_paths": ["task.json", "tests/"],
            "artifacts": artifacts, "commands": commands, "output_contract": {"public": "task specific"}}
    return task, sources, inputs


class FinalTaskContractTests(unittest.TestCase):
    def check_case(self, family, number):
        task, sources, inputs = spec(family, number)
        reads = ReadTracker()
        workflow = FinalWorkflow(reads, task["project_id"], task["allowed_paths"])
        workflow.set_listing(sources, inputs)
        reads.written("task.json", json.dumps(task))
        workflow.configure()
        self.assertTrue(workflow.configured)
        self.assertEqual(workflow.source_paths, tuple(sorted(sources.splitlines())))
        self.assertEqual(workflow.artifacts_required, tuple(task["artifacts"]))
        self.assertEqual([argv for _, argv in workflow.commands[:-1]], task["commands"])
        self.assertEqual(workflow.commands[-1][1], TESTS)
        self.assertIn("tests/test_public.py", workflow.required)
        self.assertNotIn("tests/test_analysis.py", workflow.required)
        self.assertNotIn("src/normalize.py", workflow.required)
        self.assertNotIn("artifacts/daily_campaign.csv", workflow.artifacts_required)
        for path in workflow.required:
            if path != "task.json":
                reads.written(path, "public source")
        reads.sampled.update(workflow.samples)
        self.assertTrue(workflow.discovered())
        workflow.planned = workflow.changed = True
        execution = ExecutionController(workflow)
        for argv in [*task["commands"], TESTS]:
            call = execution.next_call()
            self.assertEqual(call.name, "run_command")
            self.assertEqual(call.args["argv"], argv)
            self.assertEqual(call.args["cwd"], ".")
            workflow.observe(call, ToolResult(True, "ok", {"exit_code": 0}))
        for path in workflow.artifacts_required:
            call = execution.next_call()
            self.assertEqual(call.name, "read_file")
            self.assertEqual(call.args["path"], path)
            if path in {"artifacts/predictions.csv", "artifacts/data.json"}:
                reads.sampled.add(path)
            else:
                reads.written(path, "artifact")
            workflow.observe(call, ToolResult(True, "artifact"))
        self.assertTrue(workflow.ready())
        self.assertIsNone(execution.next_call())
        workflow.gate_failed()
        self.assertFalse(workflow.ready())


def _case(family, number):
    def test(self):
        self.check_case(family, number)
    return test


for _family in ("analytics", "etl", "ml"):
    for _number in range(1, 6):
        setattr(FinalTaskContractTests, f"test_final_{_family}_{_number:03}", _case(_family, _number))


class FinalTaskSafetyTests(unittest.TestCase):
    def test_trusted_acceptance_selects_final_workflow(self):
        task, _, _ = spec("analytics", 1)
        final = Task("uuid", "Final", "Analyze public data", task["project_id"],
                     tuple(task["allowed_paths"]), ("Implement the requirements in the protected public task.json and README.md.",))
        dev = Task("uuid", "Dev", "Analyze public data", task["project_id"],
                   tuple(task["allowed_paths"]), ("Trusted checks pass",))
        runtime = AgentRuntime(None)
        self.assertIsInstance(runtime._workflow(RunContext("run", final, "base"), ReadTracker()), FinalWorkflow)
        self.assertNotIsInstance(runtime._workflow(RunContext("run", dev, "base"), ReadTracker()), FinalWorkflow)

    def test_large_output_artifact_is_bounded_without_dataset_budget_change(self):
        reads = ReadTracker()
        reads.bounded_artifacts.add("artifacts/data.json")
        call = reads.request(ToolCall("read_file", {"path": "artifacts/data.json", "offset": 0, "limit": 7000}))
        self.assertEqual(call.args["limit"], 1024)
        reads.observe(call, ToolResult(True, "x" * 1024,
                                       {"offset": 0, "total_bytes": 2_000_000,
                                        "next_offset": 1024, "truncated": True}))
        self.assertIn("artifacts/data.json", reads.sampled)
        self.assertEqual(reads.sample_bytes, 0)

    def test_rejects_unbound_task_definition(self):
        task, sources, inputs = spec("etl", 1)
        task["allowed_paths"].append("data/")
        reads = ReadTracker()
        workflow = FinalWorkflow(reads, task["project_id"], ("src/", "artifacts/", "reports/"))
        workflow.set_listing(sources, inputs)
        reads.written("task.json", json.dumps(task))
        with self.assertRaisesRegex(Exception, "invalid_public_task_definition"):
            workflow.configure()

    def test_exhausted_samples_allow_research_to_continue(self):
        task, sources, inputs = spec("ml", 3)
        reads = ReadTracker()
        workflow = FinalWorkflow(reads, task["project_id"], task["allowed_paths"])
        workflow.set_listing(sources, inputs)
        reads.written("task.json", json.dumps(task))
        workflow.configure()
        for path in workflow.required:
            if path != "task.json":
                reads.written(path, "public source")
        workflow.sample_budget_exhausted = True
        self.assertTrue(workflow.discovered())
        self.assertIsNone(workflow.next_read())
        self.assertIn("No more dataset bytes", workflow.feedback()["dataset_sample_notice"])


if __name__ == "__main__":
    unittest.main()
