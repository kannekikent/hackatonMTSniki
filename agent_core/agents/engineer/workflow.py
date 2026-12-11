"""C03 public policy on the shared staged runtime; no task solution."""
from contracts.types import ToolResult
import ast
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

    def check_source(self, path, text):
        checked = super().check_source(path, text)
        if checked is not None or path != "src/pipeline.py":
            return checked
        tree = ast.parse(text)
        if any((isinstance(node, ast.Import) and any(alias.name == "normalize" for alias in node.names))
               or (isinstance(node, ast.ImportFrom) and node.module == "normalize") for node in ast.walk(tree)):
            return ToolResult(False, "unverified_import: the public isolated CLI does not provide direct sibling imports; preserve the inspected explicit module loader.",
                              {"error": "unverified_import", "path": path})
        return None

    def before(self, call):
        if call.name == "write_file" and call.args["path"] in self.artifacts_required:
            return ToolResult(False, "generated_artifact_required: pipeline creates all public artifacts; repair source instead.")
        return super().before(call)

    def verify_artifacts(self):
        """Public structural consistency only. Independent repeat cases belong to B/C."""
        def mismatch(path, field, expected, actual):
            return ToolResult(False, "public_artifact_consistency_failed: public generated output disagrees with its documented structure.",
                              {"error": "public_artifact_consistency_failed",
                               "public_mismatch": {"path": path, "field": field,
                                                   "expected": expected, "actual": actual}})
        try:
            raw = bytes(self.reads.files["artifacts/daily_campaign.csv"].raw)
            reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
            expected_header = ["date", "campaign_id", "impressions", "clicks", "spend_micros"]
            if reader.fieldnames != expected_header:
                return mismatch("artifacts/daily_campaign.csv", "header", ",".join(expected_header),
                                ",".join(reader.fieldnames or []))
            rows = list(reader)
            keys = [(r["date"], r["campaign_id"]) for r in rows]
            if keys != sorted(set(keys)):
                return mismatch("artifacts/daily_campaign.csv", "sort_unique_keys", True, False)
            for row in rows:
                if any(not row[k].isascii() or not row[k].isdigit() or str(int(row[k])) != row[k]
                       for k in ("impressions", "clicks", "spend_micros")) or int(row["impressions"]) == 0:
                    return mismatch("artifacts/daily_campaign.csv", "canonical_positive_counters", True, False)
            metrics = json.loads(bytes(self.reads.files["reports/metrics.json"].raw))
            counters = ("input_rows", "duplicate_rows_removed", "output_rows", "rejected_rows")
            if set(metrics) != set(counters) | {"output_sha256"}:
                return mismatch("reports/metrics.json", "keys", ",".join(sorted(set(counters) | {"output_sha256"})),
                                ",".join(sorted(metrics)) if isinstance(metrics, dict) else "invalid")
            if any(type(metrics[k]) is not int or metrics[k] < 0 for k in counters):
                return mismatch("reports/metrics.json", "nonnegative_integer_counters", True, False)
            if metrics["output_rows"] != len(rows):
                return mismatch("reports/metrics.json", "output_rows", len(rows), metrics["output_rows"])
            if metrics["rejected_rows"] != 0:
                return mismatch("reports/metrics.json", "rejected_rows", 0, metrics["rejected_rows"])
            digest = hashlib.sha256(raw).hexdigest()
            if metrics["output_sha256"] != digest:
                return mismatch("reports/metrics.json", "output_sha256", digest, str(metrics["output_sha256"]))
        except (ValueError, KeyError, TypeError, UnicodeError, AttributeError):
            return mismatch("reports/metrics.json", "parse_or_structure", "valid public artifact", "invalid")
        return ToolResult(True, "Public CSV structure and metric/hash consistency verified; idempotence still requires trusted repeat gate.")
