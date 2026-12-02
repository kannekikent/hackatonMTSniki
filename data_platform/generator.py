"""Configurable C02 synthetic datasets; the accepted C01 fixture stays untouched."""
import argparse
import hashlib
import math
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path

from data_platform.fixture import SEED, START, draw, encode, identifier, utc
from data_platform.validation import SCHEMA, validate

VERSION = "c02-v1"


@dataclass(frozen=True)
class Config:
    seed: int = SEED
    impressions: int = 30_000
    users: int = 1_000
    campaigns: int = 20
    missing_rate: float = .08
    anomaly_missing_rate: float = .6
    anomaly_ctr_multiplier: float = 3.0

    def check(self):
        for field, low, high in (("seed", 0, 2**32-1), ("impressions", 1, 200_000),
                                 ("users", 1, 50_000), ("campaigns", 2, 1_000)):
            value = getattr(self, field)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{field} must be an integer in [{low}, {high}]")
        for field, low, high in (("missing_rate", 0, 1), ("anomaly_missing_rate", 0, 1),
                                 ("anomaly_ctr_multiplier", 1, 10)):
            value = getattr(self, field)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"invalid {field}")


def generate(config=Config()):
    config.check()
    seed, n = config.seed, config.impressions
    uid = lambda entity, i: identifier(seed, "c02/" + entity, i)
    uniform = lambda stream, i: draw(seed, "c02/" + stream, i)
    tables = {name: [] for name in SCHEMA["tables"]}
    categories = ("games", "shopping", "travel")
    for i in range(config.users):
        tables["users"].append(dict(user_id=uid("user", i), interest=categories[i % 3],
                                    created_at=utc(START - timedelta(days=30))))
    for i in range(config.campaigns):
        tables["campaigns"].append(dict(campaign_id=uid("campaign", i), category=categories[i % 3],
                                        starts_at=utc(START), ends_at=utc(START + timedelta(days=10)),
                                        budget_micros=n * 20_000))
    # Last campaign is deliberately undelivered, including in the smoke dataset.
    for i in range(n + (n + 4) // 5):
        position = i % n
        bucket, offset = divmod(position * 6, n)
        day = (0, 1, 2, 3, 5, 7)[bucket]
        shown = START + timedelta(days=day, milliseconds=300_000 + offset * 85_800_000 // n)
        user = tables["users"][int(uniform("user", i) * config.users)]
        device = "mobile" if uniform("device", i) < .7 else "desktop"
        placement = "feed" if uniform("placement", i) < .6 else "banner"
        request = dict(request_id=uid("request", i), user_id=user["user_id"],
                       requested_at=utc(shown - timedelta(milliseconds=100)), device=device,
                       placement=placement, floor_price_micros=5_000,
                       auction_status="won" if i < n else "lost")
        tables["rtb_requests"].append(request)
        if i >= n:
            continue
        campaign_index = int(uniform("campaign", i) * (config.campaigns - 1))
        campaign = tables["campaigns"][campaign_index]
        anomalous = day == 5 and campaign_index == 0
        missing_rate = config.anomaly_missing_rate if anomalous else config.missing_rate
        impression = dict(impression_id=uid("impression", i), request_id=request["request_id"],
                          user_id=user["user_id"], campaign_id=campaign["campaign_id"],
                          shown_at=utc(shown), device=device, placement=placement,
                          interest_snapshot=user["interest"], category_snapshot=campaign["category"],
                          publisher_category=None if uniform("missing", i) < missing_rate else
                          ("news", "sports", "entertainment")[int(uniform("publisher", i) * 3)],
                          billed_cost_micros=10_000)
        tables["impressions"].append(impression)
        tables["events"].append(dict(event_id=uid("view", i), impression_id=impression["impression_id"],
                                     event_type="view", occurred_at=utc(shown + timedelta(seconds=1))))
        # All probability terms are functions of context available at shown_at.
        logit = (-5 + .55 * (device == "mobile") + .45 * (placement == "feed")
                 + (user["interest"] == campaign["category"]) + .4 * (17 <= shown.hour <= 21)
                 + .35 * (device == "mobile" and placement == "feed")
                 + math.log(config.anomaly_ctr_multiplier) * anomalous)
        if uniform("click", i) < 1 / (1 + math.exp(-logit)):
            clicked = shown + timedelta(seconds=1 + int(uniform("delay", i) * 86_399))
            tables["clicks"].append(dict(click_id=uid("click", i), impression_id=impression["impression_id"],
                                         clicked_at=utc(clicked)))
            if uniform("conversion", i) < .2:
                tables["events"].append(dict(event_id=uid("conversion", i),
                                             impression_id=impression["impression_id"], event_type="conversion",
                                             occurred_at=utc(clicked + timedelta(hours=1))))
    for name, rows in tables.items():
        rows.sort(key=lambda row: row[SCHEMA["tables"][name]["primary_key"]])
    result = dict(schema_version="1.0", seed=seed, observed_until=utc(START + timedelta(days=10)), tables=tables)
    validate(result)
    return result


def manifest(config, data):
    return dict(generator_version=VERSION, parameters=asdict(config),
                sha256=hashlib.sha256(encode(data)).hexdigest(),
                table_rows={k: len(v) for k, v in data["tables"].items()},
                missing_publisher_category=sum(r["publisher_category"] is None for r in data["tables"]["impressions"]),
                observed_until=data["observed_until"],
                anomaly="campaign index 0 on 2026-11-06 UTC: missingness and click log-odds shift; last campaign has no impressions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("smoke", "demo"), default="demo")
    parser.add_argument("--seed", type=int, default=SEED)
    for name in ("impressions", "users", "campaigns"):
        parser.add_argument("--" + name, type=int)
    parser.add_argument("--missing-rate", type=float, default=.08)
    parser.add_argument("--anomaly-missing-rate", type=float, default=.6)
    parser.add_argument("--anomaly-ctr-multiplier", type=float, default=3.)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    sizes = (120, 12, 4) if args.mode == "smoke" else (30_000, 1_000, 20)
    config = Config(args.seed, *(getattr(args, name) if getattr(args, name) is not None else default
                                 for name, default in zip(("impressions", "users", "campaigns"), sizes)),
                    args.missing_rate, args.anomaly_missing_rate, args.anomaly_ctr_multiplier)
    data = generate(config)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "dataset.json").write_bytes(encode(data))
    details = manifest(config, data)
    (args.output_dir / "manifest.json").write_bytes(encode(details))
    print(encode(details).decode(), end="")


if __name__ == "__main__":
    main()
