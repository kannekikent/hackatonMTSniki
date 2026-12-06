"""C03 public policy on the shared staged runtime; no task solution."""
from contracts.types import ToolResult
import csv
import hashlib
import io
import json
from agent_core.agents.analyst.workflow import AnalystWorkflow, PUBLIC_TESTS

PIPELINE = ["src/pipeline.py", "--input-dir", "data/raw", "--output-dir", "artifacts", "--report-dir", "reports"]


class EngineerWorkflow(AnalystWorkflow):
    required = ("README.md", "schemas/advertising.json", "src/pipeline.py", "src/normalize.py", "tests/test_pipeline.py")
    samples = ("data/raw/impressions.csv", "data/raw/clicks.json", "data/raw/campaigns.json", "data/raw/metadata.json")
    source_paths = ("src/pipeline.py", "src/normalize.py")
    artifacts_required = ("artifacts/daily_campaign.csv", "reports/metrics.json", "reports/report.md")
    commands = (("pipeline", PIPELINE), ("tests", PUBLIC_TESTS))
    definitions_required = {"src/pipeline.py": {"run", "main"}, "src/normalize.py": {"load_sources", "utc"}}

    def before(self, call):
        if call.name == "write_file" and call.args["path"] in self.artifacts_required:
            return ToolResult(False, "generated_artifact_required: pipeline creates all public artifacts; repair source instead.")
        return super().before(call)

    def verify_artifacts(self):
        """Public structural consistency only. Independent repeat cases belong to B/C."""
        try:
            raw = bytes(self.reads.files["artifacts/daily_campaign.csv"].raw)
            reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
            if reader.fieldnames != ["date", "campaign_id", "impressions", "clicks", "spend_micros"]:
                raise ValueError
            rows = list(reader)
            keys = [(r["date"], r["campaign_id"]) for r in rows]
            if keys != sorted(set(keys)):
                raise ValueError
            for row in rows:
                if any(not row[k].isascii() or not row[k].isdigit() or str(int(row[k])) != row[k]
                       for k in ("impressions", "clicks", "spend_micros")) or int(row["impressions"]) == 0:
                    raise ValueError
            metrics = json.loads(bytes(self.reads.files["reports/metrics.json"].raw))
            counters = ("input_rows", "duplicate_rows_removed", "output_rows", "rejected_rows")
            if (set(metrics) != set(counters) | {"output_sha256"}
                    or any(type(metrics[k]) is not int or metrics[k] < 0 for k in counters)
                    or metrics["output_rows"] != len(rows) or metrics["rejected_rows"] != 0
                    or metrics["output_sha256"] != hashlib.sha256(raw).hexdigest()):
                raise ValueError
        except (ValueError, KeyError, TypeError, UnicodeError, AttributeError):
            return ToolResult(False, "artifacts_unavailable: public CSV header/order/counters/hash are inconsistent; repair source.",
                              {"error": "artifacts_unavailable"})
        return ToolResult(True, "Public CSV structure and metric/hash consistency verified; idempotence still requires trusted repeat gate.")
