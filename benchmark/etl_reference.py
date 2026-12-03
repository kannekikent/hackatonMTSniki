"""Independent ETL acceptance oracle, never copied into the educational checkout."""
import csv
import io
import re
from datetime import timedelta
from uuid import UUID

from benchmark.safe_io import decode_json, sha256
from data_platform.validation import SCHEMA, timestamp

HEADER = ["date", "campaign_id", "impressions", "clicks", "spend_micros"]
ARTIFACTS = ("artifacts/daily_campaign.csv", "reports/metrics.json", "reports/report.md")
RAW_NAMES = ("campaigns.json", "clicks.json", "impressions.csv", "metadata.json")


class SourceError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def reference(files):
    metadata = decode_json(files["metadata.json"])
    if not isinstance(metadata, dict) or set(metadata) != {"schema_version", "observed_until"} or metadata["schema_version"] != "1.0":
        raise SourceError("schema")
    observed = timestamp(metadata["observed_until"])
    reader = csv.DictReader(io.StringIO(files["impressions.csv"].decode("utf-8"), newline=""), strict=True)
    if reader.fieldnames != list(SCHEMA["tables"]["impressions"]["fields"]): raise SourceError("schema")
    tables = {"impressions": list(reader), "clicks": decode_json(files["clicks.json"]),
              "campaigns": decode_json(files["campaigns.json"])}
    input_rows = duplicates = 0
    unique = {}
    for name, rows in tables.items():
        if not isinstance(rows, list) or len(rows) > 250_000: raise SourceError("schema")
        fields = SCHEMA["tables"][name]["fields"]
        index = {}; input_rows += len(rows)
        for raw in rows:
            if not isinstance(raw, dict) or set(raw) != set(fields): raise SourceError("schema")
            row = {}
            for key, rule in fields.items():
                value = raw[key]
                if name == "impressions":
                    if not isinstance(value, str): raise SourceError("schema")
                    if value == "" and rule.get("nullable"): value = None
                    elif rule["type"] == "integer":
                        if not re.fullmatch(r"[0-9]+", value): raise SourceError("schema")
                        value = int(value)
                row[key] = value
                if value is None and rule.get("nullable"): continue
                if type(value) is not (int if rule["type"] == "integer" else str): raise SourceError("schema")
                if "enum" in rule and value not in rule["enum"]: raise SourceError("schema")
                if "minimum" in rule and value < rule["minimum"]: raise SourceError("schema")
                if "maximum" in rule and value > rule["maximum"]: raise SourceError("schema")
                if rule.get("format") == "uuid" and str(UUID(value)) != value: raise SourceError("schema")
                if rule.get("format") == "utc_timestamp" and timestamp(value) > observed: raise SourceError("time")
            pk = row[SCHEMA["tables"][name]["primary_key"]]
            if pk in index:
                if index[pk] != row: raise SourceError("conflicting_duplicate")
                duplicates += 1
            index[pk] = row
        unique[name] = index
    campaigns, impressions, clicks = unique["campaigns"], unique["impressions"], unique["clicks"]
    requests = set(); clicked = set(); spend = {key: 0 for key in campaigns}
    for row in campaigns.values():
        if timestamp(row["starts_at"]) >= timestamp(row["ends_at"]): raise SourceError("time")
    for row in impressions.values():
        campaign = campaigns.get(row["campaign_id"])
        if campaign is None or row["request_id"] in requests: raise SourceError("relation")
        requests.add(row["request_id"])
        shown = timestamp(row["shown_at"])
        if not timestamp(campaign["starts_at"]) <= shown < timestamp(campaign["ends_at"]): raise SourceError("time")
        if shown + timedelta(hours=24) > observed: raise SourceError("time")
        spend[row["campaign_id"]] += row["billed_cost_micros"]
    if any(value > campaigns[key]["budget_micros"] for key, value in spend.items()): raise SourceError("budget")
    for row in clicks.values():
        impression = impressions.get(row["impression_id"])
        if impression is None or row["impression_id"] in clicked: raise SourceError("relation")
        if not timedelta(0) < timestamp(row["clicked_at"]) - timestamp(impression["shown_at"]) <= timedelta(hours=24):
            raise SourceError("time")
        clicked.add(row["impression_id"])
    groups = {}
    for row in impressions.values():
        key = (timestamp(row["shown_at"]).date().isoformat(), row["campaign_id"])
        group = groups.setdefault(key, [0, 0, 0])
        group[0] += 1; group[1] += row["impression_id"] in clicked; group[2] += row["billed_cost_micros"]
    stream = io.StringIO(newline=""); writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(HEADER)
    for (day, campaign), values in sorted(groups.items()): writer.writerow([day, campaign, *values])
    content = stream.getvalue().encode("utf-8")
    metrics = dict(input_rows=input_rows, duplicate_rows_removed=duplicates, output_rows=len(groups),
                   rejected_rows=0, output_sha256=sha256(content))
    return content, metrics


def validate_outputs(csv_bytes, metrics, expected_csv, expected_metrics):
    if not isinstance(metrics, dict) or set(metrics) != set(expected_metrics): raise ValueError("metrics fields")
    for field in ("input_rows", "duplicate_rows_removed", "output_rows", "rejected_rows"):
        if type(metrics[field]) is not int or not 0 <= metrics[field] <= 1_000_000: raise ValueError("integer metrics")
    if not isinstance(metrics["output_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", metrics["output_sha256"]):
        raise ValueError("output SHA256")
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"), newline=""), strict=True)
    if reader.fieldnames != HEADER: raise ValueError("mart header")
    keys = []
    for row in reader:
        if set(row) != set(HEADER): raise ValueError("mart fields")
        key = (row["date"], row["campaign_id"])
        for field in HEADER[2:]:
            if not isinstance(row[field], str) or not re.fullmatch(r"0|[1-9][0-9]*", row[field]):
                raise ValueError("mart integer")
        if int(row["clicks"]) > int(row["impressions"]) or not int(row["impressions"]): raise ValueError("mart counts")
        keys.append(key)
    if keys != sorted(set(keys)): raise ValueError("mart duplicates or order")
    if csv_bytes != expected_csv or metrics != expected_metrics: raise ValueError("independent reference mismatch")
