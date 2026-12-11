"""Offline A07 comparisons. ToolPort fixtures never run candidate code."""
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch

from contracts.types import RunContext, Task, ToolResult
from agent_core.agents.final_workflow import FinalWorkflow
from agent_core.provider import ModelGateway
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime
from agent_core.agents.analyst.workflow import AnalystWorkflow
from agent_core.tests.runtime_support import Gate, context, response, settings
from agent_core.tests.test_coord07 import MemoryTools, REVISED, discovery, write as analyst_write
from agent_core.tests.test_engineer import EngineerTools, sequence as engineer_sequence, write as engineer_write
from agent_core.tests.test_ml_engineer import MLTools, sequence as ml_sequence, write as ml_write
from agent_core.tests.test_final_tasks import spec


class FinalTools:
    def __init__(self, task, sources, inputs):
        self.calls = []
        self.files = {"task.json": json.dumps(task), "README.md": "Public task requirements",
                      "schemas/advertising.json": "{}", "schemas/ctr_policy.json": "{}",
                      "tests/test_public.py": "# public assertions\n"}
        self.files.update({path: "def main():\n    pass\n" for path in sources.splitlines()})
        self.files.update({path: "x" * 2048 for path in inputs.splitlines()
                           if path != "data/split_manifest.json"})
        if "data/split_manifest.json" in inputs.splitlines():
            self.files["data/split_manifest.json"] = "{}"
        self.artifacts = task["artifacts"]

    def cancelled(self):
        return False

    def call(self, call):
        self.calls.append(call)
        if call.name == "list_files":
            prefix = call.args["path"].rstrip("/") + "/"
            return ToolResult(True, "\n".join(sorted(p for p in self.files if p.startswith(prefix))))
        if call.name == "read_file":
            path = call.args["path"]
            if path not in self.files:
                return ToolResult(False, "public_file_missing")
            raw = self.files[path].encode("utf-8")
            start, limit = call.args.get("offset", 0), call.args.get("limit", 7000)
            end = min(len(raw), start + limit)
            return ToolResult(True, raw[start:end].decode("utf-8"), {
                "offset": start, "next_offset": end if end < len(raw) else None,
                "total_bytes": len(raw), "truncated": end < len(raw)})
        if call.name == "write_file":
            self.files[call.args["path"]] = call.args["content"]
            return ToolResult(True, "Public source written")
        if call.name == "run_command":
            for path in self.artifacts:
                self.files[path] = ("x" * 2048 if path in
                                    ("artifacts/data.json", "artifacts/predictions.csv") else "public artifact")
            return ToolResult(True, "Offline command fixture", {"exit_code": 0})
        return ToolResult(False, "unsupported_tool")


def measure(ctx, tools, replies, prefetch):
    gateway = ModelGateway(settings())
    gate = Gate()
    with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
        outcome = AgentRuntime(gateway, prefetch_public_research=prefetch).run(
            ctx, tools, lambda _: None, gate)
        payload_bytes = sum(len(json.dumps(item.args[0], ensure_ascii=False).encode("utf-8"))
                            for item in sdk.call_args_list)
        return outcome, sdk.call_count, payload_bytes, gate.calls, tools.calls


class EfficiencyTests(unittest.TestCase):
    def test_prefetch_continues_after_sample_budget_is_exhausted(self):
        class ExhaustedRuntime(AgentRuntime):
            def _workflow(self, ctx, reads):
                workflow = super()._workflow(ctx, reads)
                reads.sample_bytes = 8192
                return workflow

        gateway = ModelGateway(settings())
        tools, gate = MemoryTools(), Gate()
        replies = [discovery()[0], response(REVISED), analyst_write()]
        with patch.object(gateway, "_sdk_request", side_effect=replies) as sdk:
            outcome = ExhaustedRuntime(gateway, prefetch_public_research=True).run(
                context(max_calls=30, timeout_s=1200, max_repairs=2), tools, lambda _: None, gate)
        self.assertTrue(outcome.succeeded, outcome.error)
        self.assertEqual(gate.calls, 1)
        self.assertFalse(any(c.name == "read_file" and c.args["path"] == "data/smoke.json"
                             for c in tools.calls))
        self.assertIn("Dataset sample budget exhausted", json.dumps(sdk.call_args_list[1].args[0]))

    def test_compaction_keeps_bounded_public_sample(self):
        from agent_core.runtime.budget import RunBudget
        from agent_core.runtime.context import compact
        reads = ReadTracker()
        reads.written("README.md", "Public requirements")
        reads.written("schemas/advertising.json", "{}")
        reads.written("src/analyze.py", "def analyze(data):\n return {}\ndef main():\n pass\n")
        reads.written("tests/test_analysis.py", "# public tests")
        reads.sampled.add("data/smoke.json")
        reads.sampled_content["data/smoke.json"] = "bounded public sample"
        workflow = AnalystWorkflow(reads)
        rebuilt, info = compact([{"role": "system", "content": "Trusted profile"},
            {"role": "user", "content": "stale result" * 5000}], [], workflow,
            context().task, ["Inspect public input"], "execution", None, RunBudget(30, 1200), 16000)
        self.assertTrue(info["history_reset"])
        self.assertIn("bounded public sample", json.dumps(rebuilt))

    def compare(self, ctx, make_tools, baseline_replies, optimized_replies):
        old = measure(ctx, make_tools(), baseline_replies, False)
        new = measure(ctx, make_tools(), optimized_replies, True)
        self.assertTrue(old[0].succeeded, old[0].error)
        self.assertTrue(new[0].succeeded, new[0].error)
        self.assertEqual((old[3], new[3]), (1, 1))
        self.assertLess(new[1], old[1])
        self.assertLess(new[2], old[2])
        self.assertEqual([c.args["argv"] for c in old[4] if c.name == "run_command"],
                         [c.args["argv"] for c in new[4] if c.name == "run_command"])
        self.assertEqual([(c.args["path"], c.args["content"]) for c in old[4]
                          if c.name == "write_file" and c.args["path"].startswith("src/")],
                         [(c.args["path"], c.args["content"]) for c in new[4]
                          if c.name == "write_file" and c.args["path"].startswith("src/")])
        return old[1:3], new[1:3]

    def test_three_dev_profiles(self):
        totals = {"baseline_calls": 0, "optimized_calls": 0,
                  "baseline_payload_bytes": 0, "optimized_payload_bytes": 0}
        cases = [
            ("ads-analytics", MemoryTools, discovery(), analyst_write(), ("src/", "reports/")),
            ("ads-etl", EngineerTools, engineer_sequence(), engineer_write(),
             ("src/", "artifacts/", "reports/")),
            ("ads-ml", MLTools, ml_sequence(), ml_write(), ("src/", "artifacts/", "reports/")),
        ]
        for project, tools, discovery_replies, write, paths in cases:
            with self.subTest(project=project):
                base = context(max_calls=30, timeout_s=1200, max_repairs=2)
                ctx = replace(base, task=replace(base.task, project_id=project, allowed_paths=paths))
                old, new = self.compare(ctx, tools, [*discovery_replies, write],
                                        [discovery_replies[0], discovery_replies[-1], write])
                for kind, values in (("baseline", old), ("optimized", new)):
                    totals[kind + "_calls"] += values[0]
                    totals[kind + "_payload_bytes"] += values[1]
        if os.getenv("A07_MEASURE") == "1":
            print("A07_DEV " + json.dumps(totals))

    def test_all_fifteen_final_definitions(self):
        totals = {"baseline_calls": 0, "optimized_calls": 0,
                  "baseline_payload_bytes": 0, "optimized_payload_bytes": 0}
        for family, role, project in (("analytics", "analyst", "ads-analytics"),
                                      ("etl", "engineer", "ads-etl"),
                                      ("ml", "ml_engineer", "ads-ml")):
            for number in range(1, 6):
                with self.subTest(family=family, number=number):
                    task_spec, sources, inputs = spec(family, number)
                    task = Task("task", "Final public task", "Implement public project requirements",
                                project, tuple(task_spec["allowed_paths"]),
                                ("Implement the requirements in the protected public task.json and README.md.",))
                    ctx = RunContext("run", task, "base", max_calls=30, timeout_s=1200, max_repairs=2)
                    workflow = FinalWorkflow(ReadTracker(), project, task.allowed_paths)
                    workflow.set_listing(sources, inputs)
                    workflow.reads.written("task.json", json.dumps(task_spec))
                    workflow.configure()
                    route = response(json.dumps({"role": role, "supported": True,
                        "reason_category": "within_scope", "steps": ["Inspect public task"]}))
                    plan = response('{"steps":["Implement inspected public contract"]}')
                    edit = response(name="write_file", args={"path": sources.splitlines()[0],
                        "content": "def main():\n    pass\n# changed\n"})
                    reads = [response(name="read_file", args={"path": path})
                             for path in (*workflow.required, *workflow.samples)]
                    make_tools = lambda: FinalTools(task_spec, sources, inputs)
                    old, new = self.compare(ctx, make_tools, [route, *reads, plan, edit],
                                            [route, plan, edit])
                    for kind, values in (("baseline", old), ("optimized", new)):
                        totals[kind + "_calls"] += values[0]
                        totals[kind + "_payload_bytes"] += values[1]
        if os.getenv("A07_MEASURE") == "1":
            print("A07_FINAL " + json.dumps(totals))


if __name__ == "__main__":
    unittest.main()
