"""Trusted independent calculations; never copy this module into an agent checkout."""
import math
import re
from datetime import timedelta

from data_platform.validation import timestamp, validate

FIELDS = {"impressions", "clicks", "ctr", "missing_publisher_category"}
TOLERANCE = 1e-12


def reference_metrics(data):
    validate(data)
    campaigns = {r["campaign_id"]: dict(impressions=0, clicks=0, missing_publisher_category=0)
                 for r in data["tables"]["campaigns"]}
    delivered = {r["impression_id"]: r for r in data["tables"]["impressions"]}
    clicked = set()
    for click in data["tables"]["clicks"]:
        impression = delivered[click["impression_id"]]
        delay = timestamp(click["clicked_at"]) - timestamp(impression["shown_at"])
        if timedelta(0) < delay <= timedelta(hours=24):
            clicked.add(click["impression_id"])
    for impression_id, row in delivered.items():
        values = campaigns[row["campaign_id"]]
        values["impressions"] += 1
        values["clicks"] += impression_id in clicked
        values["missing_publisher_category"] += row["publisher_category"] is None
    totals = {field: sum(c[field] for c in campaigns.values())
              for field in FIELDS - {"ctr"}}
    for values in [totals, *campaigns.values()]:
        values["ctr"] = values["clicks"] / values["impressions"] if values["impressions"] else None
    return {**totals, "campaigns": [dict(campaign_id=key, **values)
                                   for key, values in sorted(campaigns.items())]}


def validate_metrics(value):
    def counters(row):
        for field in FIELDS - {"ctr"}:
            if type(row[field]) is not int or not 0 <= row[field] <= 200_000:
                raise ValueError("invalid integer counter")
        n = row["impressions"]
        if row["clicks"] > n or row["missing_publisher_category"] > n:
            raise ValueError("counter exceeds impressions")
        ctr = row["ctr"]
        if not n:
            if ctr is not None:
                raise ValueError("zero denominator requires null CTR")
        elif type(ctr) not in (int, float) or not math.isfinite(ctr) or not 0 <= ctr <= 1:
            raise ValueError("invalid CTR")
        elif abs(ctr - row["clicks"] / n) > TOLERANCE:
            raise ValueError("inconsistent CTR")

    if not isinstance(value, dict) or set(value) != FIELDS | {"campaigns"}:
        raise ValueError("metrics fields")
    counters(value)
    rows = value["campaigns"]
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("campaign array")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != FIELDS | {"campaign_id"}
                or not isinstance(row["campaign_id"], str) or not row["campaign_id"]
                or row["campaign_id"] in seen):
            raise ValueError("invalid or duplicate campaign")
        seen.add(row["campaign_id"])
        counters(row)
    for field in FIELDS - {"ctr"}:
        if sum(row[field] for row in rows) != value[field]:
            raise ValueError("campaign totals do not reconcile")


def compare_metrics(actual, expected):
    validate_metrics(actual)
    def same(a, b):
        for field in FIELDS:
            if field == "ctr" and b[field] is not None:
                if a[field] is None or abs(a[field] - b[field]) > TOLERANCE:
                    return False
            elif a[field] != b[field]:
                return False
        return True
    by_id = {row["campaign_id"]: row for row in actual["campaigns"]}
    if set(by_id) != {row["campaign_id"] for row in expected["campaigns"]}:
        return False
    return same(actual, expected) and all(same(by_id[row["campaign_id"]], row) for row in expected["campaigns"])


def validate_report(content, *, entrypoint="analyze.py"):
    text = content.decode("utf-8")
    groups = (("method", "метод"), ("results", "результаты"),
              ("limitations", "ограничения"), ("reproduction", "воспроизведение"))
    headings = list(re.finditer(r"(?m)^#{1,6}\s+([^\n]+)\n", text))
    sections = []
    for i, match in enumerate(headings):
        end = headings[i+1].start() if i+1 < len(headings) else len(text)
        sections.append((match.group(1).strip().lower(), text[match.end():end].strip()))
    for alternatives in groups:
        if not any(title in alternatives and len(body) >= 12 for title, body in sections):
            raise ValueError("report section missing or empty")
    if entrypoint not in text:
        raise ValueError("reproduction command missing")
