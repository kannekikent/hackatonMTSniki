"""Trusted B-side collection of stopped-sandbox outputs, never a candidate executor.

Only the controller may call this API and write evaluation storage. Fixture mode
is opt-in at materialization, for offline grader tests, not evidence of execution.
"""
from pathlib import Path

from benchmark.safe_io import (MAX_META, MAX_METRICS, MAX_REPORT, absolute, read_bytes,
                               read_json, root_fd, separate_roots, sha256, snapshot)
from data_platform.fixture import encode


def stage_inputs(candidate_dir, evaluation_dir, destination):
    """Export only pinned inputs to a new external staging directory for B."""
    candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
    destination = absolute(destination)
    platform = Path(__file__).parents[1]
    for protected in (candidate, evaluation, platform):
        if destination == protected or destination in protected.parents or protected in destination.parents:
            raise ValueError("unsafe staging location")
    with root_fd(destination.parent):
        pass
    policy = read_json(evaluation, "policy.json")
    if isinstance(policy, dict) and policy.get("task_id") == "dev-ml-001":
        from benchmark.ml_execution import stage_inputs as stage_ml
        return stage_ml(candidate, evaluation, destination)
    if isinstance(policy, dict) and policy.get("task_id") == "dev-etl-001":
        from benchmark.etl_execution import stage_inputs as stage_etl
        return stage_etl(candidate, evaluation, destination)
    if set(policy["cases"]) != {"primary", "variant", "empty"}:
        raise ValueError("unknown controlled cases")
    payloads = {}
    for case_id, case in policy["cases"].items():
        content = read_bytes(evaluation, case["input"], 128 * 1024 * 1024)
        if sha256(content) != case["sha256"]:
            raise ValueError("input hash changed")
        payloads[case_id] = content
    destination.mkdir(mode=0o700, exist_ok=False)
    for case_id, content in payloads.items():
        (destination / (case_id + ".json")).write_bytes(content)
    return {case_id: str(destination / (case_id + ".json")) for case_id in payloads}


def collect_execution(candidate_dir, evaluation_dir, case_results, *, runner="b03-sandbox-v1"):
    candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
    policy = read_json(evaluation, "policy.json", MAX_META)
    if isinstance(policy, dict) and policy.get("task_id") == "dev-ml-001":
        from benchmark.ml_execution import collect_execution as collect_ml
        return collect_ml(candidate, evaluation, case_results, runner=runner)
    if isinstance(policy, dict) and policy.get("task_id") == "dev-etl-001":
        from benchmark.etl_execution import collect_execution as collect_etl
        return collect_etl(candidate, evaluation, case_results, runner=runner)
    if runner not in ("b03-sandbox-v1", "trusted-fixture-v1"):
        raise ValueError("unknown runner")
    if runner == "trusted-fixture-v1" and not policy["allow_fixture_evidence"]:
        raise ValueError("fixture evidence disabled")
    if set(case_results) != set(policy["cases"]):
        raise ValueError("all controlled cases required")
    receipt = dict(version="c02-execution-v1", runner=runner,
                   candidate_sha256=snapshot(candidate)["sha256"], cases={})
    outputs = {}
    for case_id, case in policy["cases"].items():
        result = case_results[case_id]
        if set(result) != {"exit_code", "output_dir"} or type(result["exit_code"]) is not int:
            raise ValueError("invalid execution result")
        output = Path(result["output_dir"])
        # Reject candidate-owned output roots and private storage as output roots.
        separate_roots(candidate, output)
        separate_roots(evaluation, output)
        input_bytes = read_bytes(evaluation, case["input"], 128 * 1024 * 1024)
        if sha256(input_bytes) != case["sha256"]:
            raise ValueError("controlled input changed")
        metrics = read_bytes(output, "metrics.json", MAX_METRICS)
        report = read_bytes(output, "report.md", MAX_REPORT)
        receipt["cases"][case_id] = dict(exit_code=result["exit_code"], input_sha256=case["sha256"],
                                         metrics_sha256=sha256(metrics), report_sha256=sha256(report))
        outputs[case_id] = (metrics, report)
    if snapshot(candidate)["sha256"] != receipt["candidate_sha256"]:
        raise ValueError("candidate changed during collection")
    # New results only; B removes/archives a prior attempt outside this API.
    target = evaluation / "results"
    target.mkdir(mode=0o700, exist_ok=False)
    for case_id, (metrics, report) in outputs.items():
        folder = target / case_id
        folder.mkdir()
        (folder / "metrics.json").write_bytes(metrics)
        (folder / "report.md").write_bytes(report)
    receipt_path = evaluation / "execution.json"
    with receipt_path.open("xb") as stream:
        stream.write(encode(receipt))
    return receipt
