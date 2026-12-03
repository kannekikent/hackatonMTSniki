"""Independent dev-etl-001 grading: data-only, no candidate imports or execution."""
import csv

from benchmark.etl_protocol import ALLOWED, CASE_ORDER, PROJECT_ID, TASK_ID, inputs, policy, output_files
from benchmark.etl_reference import ARTIFACTS, SourceError, reference, validate_outputs
from benchmark.reference import validate_report
from benchmark.safe_io import (MAX_DATA, MAX_METRICS, MAX_REPORT, decode_json, read_bytes,
                               separate_roots, sha256, snapshot)
from benchmark.specs import validate_grade_result


def grade_etl(task_id, candidate_dir, evaluation_dir):
    checks = []; metrics = dict(execution_verified=0, fixture_mode=0)
    def check(name, passed):
        checks.append(dict(name=name, passed=bool(passed), detail="ETL acceptance check"))
        if not passed: raise ValueError("ETL check failed")
    stage = "etl_policy"
    try:
        candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
        spec, policy_hash = policy(evaluation)
        check("etl_task_binding", task_id == TASK_ID)
        raw_source = read_bytes(evaluation, "source.json", MAX_DATA)
        check("etl_source_hash", sha256(raw_source) == spec["source_sha256"])
        current = snapshot(candidate); base = spec["baseline"]["files"]
        check("etl_protected_paths", all(current["files"].get(name) == digest and
              current["modes"][name] == spec["baseline"]["modes"][name]
              for name, digest in base.items() if not name.startswith(tuple(ALLOWED))))
        check("etl_allowed_paths", all(name in base or name.startswith(tuple(ALLOWED)) for name in current["files"]))
        check("etl_source_change", any(name.startswith("src/") and name.endswith(".py") and digest != base.get(name)
                                        for name, digest in current["files"].items()))
        stage = "etl_primary"
        primary_files = inputs(evaluation, spec["cases"]["primary"])
        check("etl_primary_inputs", spec["primary_input_sha256"] == spec["cases"]["primary"]["input_sha256"]
              and all(base["data/raw/"+name] == sha256(raw) for name, raw in primary_files.items()))
        expected_csv, expected_metrics = reference(primary_files)
        output = read_bytes(candidate, ARTIFACTS[0], MAX_DATA)
        reported = decode_json(read_bytes(candidate, ARTIFACTS[1], MAX_METRICS))
        validate_outputs(output, reported, expected_csv, expected_metrics)
        validate_report(read_bytes(candidate, ARTIFACTS[2], MAX_REPORT), entrypoint="pipeline.py")
        check("etl_artifacts", True)
        stage = "etl_execution"
        from benchmark.safe_io import read_json
        receipt = read_json(evaluation, "execution.json")
        check("etl_execution_binding", receipt["version"] == "c03-execution-v1"
              and receipt["task_id"] == TASK_ID and receipt["project_id"] == PROJECT_ID
              and receipt["policy_sha256"] == policy_hash and receipt["candidate_sha256"] == current["sha256"]
              and receipt["case_order"] == list(CASE_ORDER) and set(receipt["cases"]) == set(CASE_ORDER))
        fixture_mode = receipt["runner"] == "trusted-fixture-v1"
        check("etl_runner", receipt["runner"] == "b03-sandbox-v1" or
              (fixture_mode and spec["allow_fixture_evidence"] is True))
        metrics["fixture_mode"] = int(fixture_mode)
        marts = {}
        for key in CASE_ORDER:
            stage = "etl_" + key
            case, evidence = spec["cases"][key], receipt["cases"][key]
            case_files = inputs(evaluation, case)
            check(key+"_execution", type(evidence["exit_code"]) is int and evidence["exit_code"] == case["expected_exit_code"]
                  and evidence["input_sha256"] == case["input_sha256"]
                  and evidence["state_source_case"] == case["state_source_case"])
            actual_files = output_files(evaluation/"results"/key)
            if key == "conflict":
                try: reference(case_files)
                except SourceError as error:
                    if error.code != "conflicting_duplicate": raise
                else: raise ValueError("conflict reference must reject")
                check("conflict_no_partial_output", not actual_files and evidence["files"] == {})
                continue
            check(key+"_artifacts", set(actual_files) == set(ARTIFACTS) and actual_files == evidence["files"])
            values = {name: read_bytes(evaluation, "results/"+key+"/"+name,
                      MAX_METRICS if name.endswith("metrics.json") else MAX_REPORT if name.endswith("report.md") else MAX_DATA)
                      for name in ARTIFACTS}
            expected_csv, expected_metrics = reference(case_files)
            validate_outputs(values[ARTIFACTS[0]], decode_json(values[ARTIFACTS[1]]), expected_csv, expected_metrics)
            validate_report(values[ARTIFACTS[2]], entrypoint="pipeline.py")
            marts[key] = values[ARTIFACTS[0]]
            check(key+"_reference", True)
        check("etl_idempotent_order_independent", marts["primary"] == marts["repeat"] == marts["shuffled"])
        check("etl_snapshot_unchanged", snapshot(candidate)["sha256"] == current["sha256"])
        metrics["execution_verified"] = int(not fixture_mode)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError, UnicodeError, csv.Error):
        if not checks or checks[-1]["passed"]:
            checks.append(dict(name=stage, passed=False, detail="Invalid ETL artifact, input or trusted execution evidence"))
    result = dict(passed=bool(checks) and all(c["passed"] for c in checks), checks=checks, metrics=metrics)
    validate_grade_result(result)
    return result
