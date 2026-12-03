"""Executable starting ETL: aggregation works, but duplicate handling and append need repair."""
import argparse
import csv
import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path

spec = importlib.util.spec_from_file_location("normalize", Path(__file__).with_name("normalize.py"))
normalize = importlib.util.module_from_spec(spec)
spec.loader.exec_module(normalize)
HEADER = ["date", "campaign_id", "impressions", "clicks", "spend_micros"]


def run(input_dir, output_dir, report_dir, schema_file):
    tables = normalize.load_sources(input_dir, schema_file)
    # Known starting defect: exact duplicate rows are joined/aggregated without removal.
    click_counts = Counter(row["impression_id"] for row in tables["clicks"])
    groups = {}
    for row in tables["impressions"]:
        key = (row["shown_at"][:10], row["campaign_id"])
        values = groups.setdefault(key, [0, 0, 0])
        values[0] += 1; values[1] += click_counts[row["impression_id"]]
        values[2] += row["billed_cost_micros"]
    output_dir, report_dir = Path(output_dir), Path(report_dir)
    output_dir.mkdir(parents=True, exist_ok=True); report_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "daily_campaign.csv"
    # Known starting defect: repeat runs append instead of replacing the complete mart.
    exists = target.exists()
    with target.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        if not exists: writer.writerow(HEADER)
        for (day, campaign), values in sorted(groups.items()): writer.writerow([day, campaign, *values])
    with target.open(encoding="utf-8", newline="") as stream: output_rows = len(list(csv.DictReader(stream)))
    metrics = dict(input_rows=sum(map(len, tables.values())), duplicate_rows_removed=0,
                   output_rows=output_rows, rejected_rows=0,
                   output_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (report_dir / "metrics.json").write_text(json.dumps(metrics, sort_keys=True, indent=2)+"\n", encoding="utf-8")
    (report_dir / "report.md").write_text(
        "# Advertising ETL\n\n## Method\nNormalize CSV/JSON and aggregate delivered impressions by UTC day and campaign.\n\n"
        f"## Results\nOutput rows: {output_rows}; input rows: {metrics['input_rows']}.\n\n"
        "## Limitations\nExact duplicates and repeated execution are known baseline defects requiring repair.\n\n"
        "## Reproduction\npython -I -B src/pipeline.py --input-dir data/raw --output-dir artifacts --report-dir reports\n",
        encoding="utf-8")
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts"))
    parser.add_argument("--report-dir", type=Path, default=Path("reports"))
    args = parser.parse_args()
    try:
        run(args.input_dir, args.output_dir, args.report_dir,
            Path(__file__).parents[1] / "schemas/advertising.json")
    except (ValueError, KeyError, TypeError, OSError):
        parser.exit(2, "Invalid ETL source; output not committed\n")


if __name__ == "__main__": main()
