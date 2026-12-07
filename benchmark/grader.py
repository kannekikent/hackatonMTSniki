"""Independent data-only grader for dev-analytics-001. No candidate code execution."""
import argparse
import json
from pathlib import Path

from benchmark.reference import compare_metrics, reference_metrics, validate_metrics, validate_report
from benchmark.safe_io import (MAX_DATA, MAX_META, MAX_METRICS, MAX_REPORT, read_bytes,
                               read_json, separate_roots, sha256, snapshot)
from benchmark.specs import validate_grade_result

TASK_ID = "dev-analytics-001"


def grade(task_id: str, candidate_dir: Path, evaluation_dir: Path) -> dict:
    if isinstance(task_id,str) and task_id.startswith("final-"):
        from benchmark.final_grader import grade_final
        return grade_final(task_id,candidate_dir,evaluation_dir)
    if task_id == "dev-ml-001":
        from benchmark.ml_grader import grade_ml
        return grade_ml(task_id, candidate_dir, evaluation_dir)
    if task_id == "dev-etl-001":
        from benchmark.etl_grader import grade_etl
        return grade_etl(task_id, candidate_dir, evaluation_dir)
    checks = []
    metrics = {"execution_verified": 0, "fixture_mode": 0}

    def check(name, passed, detail=""):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        if not passed:
            raise ValueError("check failed")

    stage = "task"
    try:
        check("known_task", task_id == TASK_ID, "Supported development task")
        stage = "storage"
        candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
        policy = read_json(evaluation, "policy.json", MAX_META)
        check("trusted_policy", policy["version"] == "c02-analytics-v1" and policy["task_id"] == TASK_ID
              and policy["allowed_paths"] == ["src/", "reports/"]
              and set(policy["cases"]) == {"primary", "variant", "empty"}
              and policy["cases"]["primary"]["sha256"] == policy["source_sha256"]
              and policy["baseline"]["files"]["data/smoke.json"] == policy["source_sha256"])
        stage = "source"
        raw_source = read_bytes(evaluation, "source.json", MAX_DATA)
        check("immutable_source", sha256(raw_source) == policy["source_sha256"])
        from benchmark.safe_io import decode_json
        expected = reference_metrics(decode_json(raw_source))
        stage = "snapshot"
        current = snapshot(candidate)
        base = policy["baseline"]["files"]
        files = current["files"]
        check("protected_paths", all(files.get(path) == digest
                                     and current["modes"][path] == policy["baseline"]["modes"][path]
                                     for path, digest in base.items()
                                     if not path.startswith(("src/", "reports/"))))
        check("allowed_paths", all(path in base or path.startswith(("src/", "reports/")) for path in files))
        check("source_change", any(path.startswith("src/") and path.endswith(".py")
                                   and digest != base.get(path) for path, digest in files.items()))
        stage = "artifacts"
        actual = read_json(candidate, "reports/metrics.json", MAX_METRICS)
        validate_metrics(actual)
        check("reference_metrics", compare_metrics(actual, expected), "Independent counters, campaigns and CTR")
        validate_report(read_bytes(candidate, "reports/report.md", MAX_REPORT))
        check("report_sections", True, "Required sections and reproduction command present")
        stage = "execution"
        receipt = read_json(evaluation, "execution.json", MAX_META)
        check("execution_snapshot", receipt["version"] == "c02-execution-v1"
              and receipt["candidate_sha256"] == current["sha256"])
        runner = receipt["runner"]
        fixture_mode = runner == "trusted-fixture-v1"
        check("trusted_execution_mode", runner == "b03-sandbox-v1" or
              (fixture_mode and policy["allow_fixture_evidence"] is True))
        metrics["fixture_mode"] = int(fixture_mode)
        check("all_execution_cases", set(receipt["cases"]) == set(policy["cases"]))
        for case_id, case in sorted(policy["cases"].items()):
            stage = "controlled_" + case_id
            case_receipt = receipt["cases"][case_id]
            input_bytes = read_bytes(evaluation, case["input"], MAX_DATA)
            fresh_metrics = read_bytes(evaluation, "results/" + case_id + "/metrics.json", MAX_METRICS)
            fresh_report = read_bytes(evaluation, "results/" + case_id + "/report.md", MAX_REPORT)
            check(case_id + "_provenance", type(case_receipt["exit_code"]) is int
                  and case_receipt["exit_code"] == 0
                  and case_receipt["input_sha256"] == case["sha256"] == sha256(input_bytes)
                  and case_receipt["metrics_sha256"] == sha256(fresh_metrics)
                  and case_receipt["report_sha256"] == sha256(fresh_report))
            check(case_id + "_values", compare_metrics(decode_json(fresh_metrics),
                                                       reference_metrics(decode_json(input_bytes))),
                  "Controlled-input output checked independently")
            validate_report(fresh_report)
        check("snapshot_unchanged", snapshot(candidate)["sha256"] == current["sha256"])
        metrics["execution_verified"] = int(not fixture_mode)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError, UnicodeError):
        if not checks or checks[-1]["passed"]:
            checks.append(dict(name=stage, passed=False,
                               detail="Missing, unsafe or invalid data; execution evidence required"))
    result = dict(passed=bool(checks) and all(c["passed"] for c in checks), checks=checks, metrics=metrics)
    validate_grade_result(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--evaluation-dir", type=Path, required=True)
    args = parser.parse_args()
    result = grade(args.task_id, args.candidate_dir, args.evaluation_dir)
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
