"""Deterministic CSV/JSON source export; no reference solution or output mart."""
import copy
import csv
import io

from data_platform.fixture import encode
from data_platform.validation import SCHEMA, validate

RAW_NAMES = ("campaigns.json", "clicks.json", "impressions.csv", "metadata.json")


def raw_files(data, *, shuffled=False, conflict=False):
    validate(data)
    impressions = copy.deepcopy(data["tables"]["impressions"])
    clicks = copy.deepcopy(data["tables"]["clicks"])
    campaigns = copy.deepcopy(data["tables"]["campaigns"])
    if impressions:
        impressions.extend([copy.deepcopy(impressions[0]), copy.deepcopy(impressions[0])])
    if clicks:
        clicks.append(copy.deepcopy(clicks[0]))
    if conflict:
        if not impressions:
            raise ValueError("conflict case requires an impression")
        impressions[-1]["billed_cost_micros"] += 1
    if shuffled:
        impressions.reverse(); clicks.reverse(); campaigns.reverse()
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(SCHEMA["tables"]["impressions"]["fields"]), lineterminator="\n")
    writer.writeheader(); writer.writerows(impressions)
    return {"impressions.csv": stream.getvalue().encode("utf-8"), "clicks.json": encode(clicks),
            "campaigns.json": encode(campaigns), "metadata.json": encode({
                "schema_version": data["schema_version"], "observed_until": data["observed_until"]})}
