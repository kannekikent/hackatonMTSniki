"""Rebuild the fixed, small C01 fixture using only Python's standard library."""
import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid5

ROOT = Path(__file__).parent
SEED = 20261201
NAMESPACE = UUID("c01da7a0-4b13-5b58-b098-c4a650c0a001")
START = datetime(2026, 11, 1, tzinfo=timezone.utc)
FIXTURE = ROOT / "fixtures" / "smoke.json"


def identifier(seed, entity, index):
    return str(uuid5(NAMESPACE, f"v1:{seed}:{entity}:{index}"))


def draw(seed, stream, index):
    """Independent named streams; use 53 bits so the result is always < 1."""
    raw = hashlib.sha256(f"v1:{seed}:{stream}:{index}".encode("ascii")).digest()
    return (int.from_bytes(raw[:8], "big") >> 11) / (1 << 53)


def utc(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def make_fixture(seed=SEED):
    """Exactly 120 impressions, 132 requests; intentionally not a C02 generator."""
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("seed must be an unsigned 32-bit integer")
    tables = {name: [] for name in
              ("users", "campaigns", "rtb_requests", "impressions", "clicks", "events")}
    for i in range(12):
        tables["users"].append({
            "user_id": identifier(seed, "user", i),
            "created_at": utc(START - timedelta(days=30)),
            "interest": ("games", "shopping", "travel")[i % 3],
        })
    for i in range(3):
        tables["campaigns"].append({
            "campaign_id": identifier(seed, "campaign", i),
            "category": ("games", "shopping", "travel")[i],
            "starts_at": utc(START), "ends_at": utc(START + timedelta(days=10)),
            "budget_micros": 1_000_000_000,
        })
    # Train: Nov 1-4; Nov 5 embargo; validation: Nov 6; Nov 7 embargo; test: Nov 8.
    for i in range(132):
        if i < 120:
            day = (0, 1, 2, 3, 5, 7)[i // 20]
            shown = START + timedelta(days=day, hours=i % 20, minutes=5)
        else:
            shown = START + timedelta(hours=i - 120, minutes=30)
        user = tables["users"][int(draw(seed, "user", i) * 12)]
        campaign = tables["campaigns"][int(draw(seed, "campaign", i) * 3)]
        device = "mobile" if draw(seed, "device", i) < .7 else "desktop"
        placement = "feed" if draw(seed, "placement", i) < .6 else "banner"
        request = {
            "request_id": identifier(seed, "request", i), "user_id": user["user_id"],
            "requested_at": utc(shown - timedelta(milliseconds=100)),
            "device": device, "placement": placement, "floor_price_micros": 5_000,
            "auction_status": "won" if i < 120 else "lost",
        }
        tables["rtb_requests"].append(request)
        if i >= 120:
            continue
        impression = {
            "impression_id": identifier(seed, "impression", i),
            "request_id": request["request_id"], "user_id": user["user_id"],
            "campaign_id": campaign["campaign_id"], "shown_at": utc(shown),
            "device": device, "placement": placement,
            "interest_snapshot": user["interest"],
            "category_snapshot": campaign["category"],
            "publisher_category": None if draw(seed, "missing", i) < .1 else "news",
            "billed_cost_micros": 10_000,
        }
        tables["impressions"].append(impression)
        tables["events"].append({
            "event_id": identifier(seed, "view", i),
            "impression_id": impression["impression_id"], "event_type": "view",
            "occurred_at": utc(shown + timedelta(seconds=1)),
        })
        # All terms are known at impression time. No label, cost, or future event term.
        logit = (-4.0 + .55 * (device == "mobile") + .45 * (placement == "feed")
                 + 1.0 * (user["interest"] == campaign["category"])
                 + .4 * (17 <= shown.hour <= 21)
                 + .35 * (device == "mobile" and placement == "feed"))
        probability = 1 / (1 + math.exp(-logit))
        if draw(seed, "click", i) < probability:
            clicked = shown + timedelta(seconds=1 + int(draw(seed, "delay", i) * 3599))
            tables["clicks"].append({
                "click_id": identifier(seed, "click", i),
                "impression_id": impression["impression_id"], "clicked_at": utc(clicked),
            })
            if draw(seed, "conversion", i) < .2:
                tables["events"].append({
                    "event_id": identifier(seed, "conversion", i),
                    "impression_id": impression["impression_id"], "event_type": "conversion",
                    "occurred_at": utc(clicked + timedelta(hours=1)),
                })
    for name in tables:
        pk = {"users": "user_id", "campaigns": "campaign_id", "rtb_requests": "request_id",
              "impressions": "impression_id", "clicks": "click_id", "events": "event_id"}[name]
        tables[name].sort(key=lambda row: row[pk])
    return {"schema_version": "1.0", "seed": seed,
            "observed_until": utc(START + timedelta(days=10)), "tables": tables}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--output", type=Path)
    args = parser.parse_args()
    content = encode(make_fixture(args.seed))
    if args.check:
        if content != FIXTURE.read_bytes():
            raise SystemExit("Fixture differs; check seed/version/bytes")
        print("Fixture reproducible:", hashlib.sha256(content).hexdigest())
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(content)


if __name__ == "__main__":
    main()
