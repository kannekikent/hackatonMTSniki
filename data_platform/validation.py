"""Validation for the deliberately small, documented C01 relational schema dialect."""
import json
import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).parent
SCHEMA = json.loads((ROOT / "schemas" / "advertising.json").read_text())
POLICY = json.loads((ROOT / "schemas" / "ctr_policy.json").read_text())


def timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", value):
        raise ValueError("expected UTC timestamp YYYY-MM-DDTHH:MM:SS.sssZ")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate(data):
    """Raise ValueError on structural, relational, temporal or business-rule errors."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    require(set(data) == {"schema_version", "seed", "observed_until", "tables"}, "document fields")
    require(data["schema_version"] == SCHEMA["schema_version"], "schema version")
    require(type(data["seed"]) is int and 0 <= data["seed"] < 2**32, "seed")
    observed = timestamp(data["observed_until"])
    tables = data["tables"]
    require(set(tables) == set(SCHEMA["tables"]), "table names")
    indexes = {}
    for name, spec in SCHEMA["tables"].items():
        rows = tables[name]
        require(isinstance(rows, list), f"{name}: row array")
        seen = {tuple(keys): set() for keys in [[spec["primary_key"]], *spec.get("unique", [])]}
        for row in rows:
            require(set(row) == set(spec["fields"]), f"{name}: fields")
            for field, rule in spec["fields"].items():
                value = row[field]
                if value is None and rule.get("nullable", False):
                    continue
                kind = rule["type"]
                valid = ((kind == "string" and isinstance(value, str)) or
                         (kind == "integer" and type(value) is int) or
                         (kind == "number" and type(value) in (int, float) and math.isfinite(value)))
                require(valid, f"{name}.{field}: type")
                if "enum" in rule:
                    require(value in rule["enum"], f"{name}.{field}: enum")
                for bound, compare in (("minimum", lambda a, b: a >= b),
                                       ("maximum", lambda a, b: a <= b)):
                    if bound in rule:
                        require(compare(value, rule[bound]), f"{name}.{field}: {bound}")
                if rule.get("format") == "uuid":
                    require(str(UUID(value)) == value, f"{name}.{field}: canonical UUID")
                if rule.get("format") == "utc_timestamp":
                    require(timestamp(value) <= observed, f"{name}.{field}: future timestamp")
            for keys, values in seen.items():
                key = tuple(row[k] for k in keys)
                require(key not in values, f"{name}: duplicate {keys}")
                values.add(key)
        indexes[name] = {r[spec["primary_key"]]: r for r in rows}
    for name, spec in SCHEMA["tables"].items():
        for fk in spec.get("foreign_keys", []):
            for row in tables[name]:
                require(row[fk["field"]] in indexes[fk["table"]], f"{name}: foreign key {fk['field']}")
    impressions_by_request = {r["request_id"]: r for r in tables["impressions"]}
    clicks = {r["impression_id"]: r for r in tables["clicks"]}
    spend = {key: 0 for key in indexes["campaigns"]}
    for row in tables["campaigns"]:
        require(timestamp(row["starts_at"]) < timestamp(row["ends_at"]), "campaign interval")
    for row in tables["rtb_requests"]:
        require(timestamp(indexes["users"][row["user_id"]]["created_at"]) <= timestamp(row["requested_at"]), "user before request")
        require((row["auction_status"] == "won") == (row["request_id"] in impressions_by_request), "auction cardinality")
    for row in tables["impressions"]:
        shown = timestamp(row["shown_at"])
        user = indexes["users"][row["user_id"]]
        campaign = indexes["campaigns"][row["campaign_id"]]
        request = indexes["rtb_requests"][row["request_id"]]
        require(timedelta(0) <= shown - timestamp(request["requested_at"]) <= timedelta(seconds=1), "auction latency")
        require(row["user_id"] == request["user_id"] and row["device"] == request["device"]
                and row["placement"] == request["placement"], "request context")
        require(row["interest_snapshot"] == user["interest"] and row["category_snapshot"] == campaign["category"], "immutable snapshot")
        require(timestamp(campaign["starts_at"]) <= shown < timestamp(campaign["ends_at"]), "campaign active")
        require(shown + timedelta(hours=24) <= observed, "unmatured label")
        require(row["billed_cost_micros"] >= request["floor_price_micros"], "auction floor")
        spend[row["campaign_id"]] += row["billed_cost_micros"]
    require(all(cost <= indexes["campaigns"][key]["budget_micros"] for key, cost in spend.items()), "campaign budget")
    for row in tables["clicks"]:
        shown = timestamp(indexes["impressions"][row["impression_id"]]["shown_at"])
        require(timedelta(0) < timestamp(row["clicked_at"]) - shown <= timedelta(hours=24), "click window")
    for row in tables["events"]:
        shown = timestamp(indexes["impressions"][row["impression_id"]]["shown_at"])
        happened = timestamp(row["occurred_at"])
        require(shown <= happened <= shown + timedelta(days=7), "event window")
        if row["event_type"] == "conversion":
            click = clicks.get(row["impression_id"])
            require(click is not None and timestamp(click["clicked_at"]) < happened, "conversion after click")


def feature_rows(data):
    """Explicit projection: outcomes and join identifiers cannot become model features."""
    return [{**{name: row[name] for name in POLICY["snapshot_features"]},
             "hour_utc": timestamp(row["shown_at"]).hour}
            for row in data["tables"]["impressions"]]


def split_ids(data):
    """Half-open chronological windows, embargo rows excluded, no random split."""
    result = {name: [] for name in POLICY["splits"]}
    for row in data["tables"]["impressions"]:
        shown = timestamp(row["shown_at"])
        for name, window in POLICY["splits"].items():
            if timestamp(window["start"]) <= shown < timestamp(window["end"]):
                result[name].append(row["impression_id"])
    return result
