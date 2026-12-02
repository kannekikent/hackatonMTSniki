"""Working starting point: impression volume. Extend this analysis for the task."""
import argparse
import json
from pathlib import Path


def analyze(data):
    return {"impressions": len(data["tables"]["impressions"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/smoke.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding="utf-8"))
    metrics = analyze(data)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "metrics.json").write_text(
        json.dumps(metrics, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    report = ("# Advertising analysis\n\n## Method\nCount delivered impressions from the immutable input.\n\n"
              f"## Results\nDelivered impressions: {metrics['impressions']}.\n\n"
              "## Limitations\nBaseline covers volume only; campaign CTR and missingness require implementation.\n\n"
              "## Reproduction\npython -B src/analyze.py --input data/smoke.json --output-dir reports\n")
    (args.output_dir / "report.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
