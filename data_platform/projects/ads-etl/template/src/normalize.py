"""Source normalization and integrity checks. Exact duplicates remain in the lists."""
import csv
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID


def utc(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", value):
        raise ValueError("expected UTC timestamp with milliseconds and Z")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def load_sources(directory, schema_file):
    directory = Path(directory)
    schema = json.loads(Path(schema_file).read_text(encoding="utf-8"))
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    if set(metadata) != {"schema_version", "observed_until"} or metadata["schema_version"] != "1.0":
        raise ValueError("invalid source metadata")
    observed = utc(metadata["observed_until"])
    with (directory / "impressions.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = schema["tables"]["impressions"]["fields"]
        if reader.fieldnames != list(fields):
            raise ValueError("invalid CSV header")
        impressions = list(reader)
    result = {"impressions": impressions}
    for name in ("clicks", "campaigns"):
        result[name] = json.loads((directory / (name + ".json")).read_text(encoding="utf-8"))
    for name, rows in result.items():
        fields = schema["tables"][name]["fields"]
        if not isinstance(rows, list): raise ValueError("row array required")
        known = {}
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(fields): raise ValueError("invalid fields")
            for key, rule in fields.items():
                value = row[key]
                if name == "impressions":
                    if value == "" and rule.get("nullable"): value = None
                    elif rule["type"] == "integer":
                        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
                            raise ValueError("invalid CSV integer")
                        value = int(value)
                    row[key] = value
                if value is None and rule.get("nullable"): continue
                expected = int if rule["type"] == "integer" else str
                if type(value) is not expected: raise ValueError("invalid field type")
                if "enum" in rule and value not in rule["enum"]: raise ValueError("invalid enum")
                if "minimum" in rule and value < rule["minimum"]: raise ValueError("out of range")
                if "maximum" in rule and value > rule["maximum"]: raise ValueError("out of range")
                if rule.get("format") == "uuid" and str(UUID(value)) != value: raise ValueError("invalid UUID")
                if rule.get("format") == "utc_timestamp" and utc(value) > observed: raise ValueError("future timestamp")
            primary = schema["tables"][name]["primary_key"]
            old = known.get(row[primary])
            if old is not None and old != row: raise ValueError("conflicting duplicate")
            known[row[primary]] = row
    campaigns = {r["campaign_id"]: r for r in result["campaigns"]}
    impressions_by_id = {r["impression_id"]: r for r in impressions}
    for campaign in campaigns.values():
        if utc(campaign["starts_at"]) >= utc(campaign["ends_at"]): raise ValueError("campaign interval")
    for row in impressions:
        campaign = campaigns.get(row["campaign_id"])
        if campaign is None: raise ValueError("campaign FK")
        shown = utc(row["shown_at"])
        if not utc(campaign["starts_at"]) <= shown < utc(campaign["ends_at"]): raise ValueError("inactive campaign")
        if shown + timedelta(hours=24) > observed: raise ValueError("unmatured impression")
    seen_impressions = {}
    for row in result["clicks"]:
        impression = impressions_by_id.get(row["impression_id"])
        if impression is None: raise ValueError("click FK")
        if not timedelta(0) < utc(row["clicked_at"]) - utc(impression["shown_at"]) <= timedelta(hours=24):
            raise ValueError("click window")
        previous = seen_impressions.get(row["impression_id"])
        if previous is not None and previous != row["click_id"]: raise ValueError("multiple clicks per impression")
        seen_impressions[row["impression_id"]] = row["click_id"]
    return result
