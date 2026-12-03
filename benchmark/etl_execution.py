"""Trusted, task-bound collection of B03 ETL execution outputs. Does not execute code."""
from pathlib import Path

from benchmark.etl_protocol import CASE_ORDER, PROJECT_ID, TASK_ID, inputs, policy, output_files
from benchmark.etl_reference import ARTIFACTS
from benchmark.safe_io import (MAX_DATA, MAX_METRICS, MAX_REPORT, absolute, read_bytes,
                               root_fd, separate_roots, sha256, snapshot)
from data_platform.fixture import encode


def stage_inputs(candidate_dir, evaluation_dir, destination):
    candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
    destination = absolute(destination)
    for protected in (candidate, evaluation, Path(__file__).parents[1]):
        if destination == protected or destination in protected.parents or protected in destination.parents:
            raise ValueError("unsafe ETL staging")
    with root_fd(destination.parent): pass
    spec, _ = policy(evaluation)
    payloads = {key: inputs(evaluation, spec["cases"][key]) for key in CASE_ORDER}
    destination.mkdir(mode=0o700, exist_ok=False)
    for key, files in payloads.items():
        folder = destination/key; folder.mkdir()
        for name, content in files.items(): (folder/name).write_bytes(content)
    return {key: str(destination/key) for key in CASE_ORDER}


def collect_execution(candidate_dir, evaluation_dir, case_results, *, runner="b03-sandbox-v1"):
    candidate, evaluation = separate_roots(candidate_dir, evaluation_dir)
    spec, policy_hash = policy(evaluation)
    if runner not in ("b03-sandbox-v1", "trusted-fixture-v1"): raise ValueError("unknown runner")
    if runner == "trusted-fixture-v1" and spec["allow_fixture_evidence"] is not True: raise ValueError("fixture mode disabled")
    if list(case_results) != list(CASE_ORDER): raise ValueError("ETL case order required")
    digest = snapshot(candidate)["sha256"]
    receipt = dict(version="c03-execution-v1", task_id=TASK_ID, project_id=PROJECT_ID,
                   policy_sha256=policy_hash, candidate_sha256=digest, runner=runner,
                   case_order=list(CASE_ORDER), cases={})
    outputs = {}
    for key in CASE_ORDER:
        case, result = spec["cases"][key], case_results[key]
        if (set(result) != {"exit_code", "output_dir", "state_source_case"}
                or type(result["exit_code"]) is not int or result["state_source_case"] != case["state_source_case"]):
            raise ValueError("ETL execution provenance")
        output = Path(result["output_dir"])
        separate_roots(candidate, output); separate_roots(evaluation, output)
        inputs(evaluation, case)
        found = output_files(output)
        wanted = set(ARTIFACTS) if case["expected_exit_code"] == 0 else set()
        if set(found) != wanted: raise ValueError("ETL output allowlist or partial error output")
        contents = {name: read_bytes(output, name,
                    MAX_METRICS if name.endswith("metrics.json") else MAX_REPORT if name.endswith("report.md") else MAX_DATA)
                    for name in sorted(wanted)}
        receipt["cases"][key] = dict(input_sha256=case["input_sha256"], exit_code=result["exit_code"],
                                     state_source_case=result["state_source_case"],
                                     files={name: sha256(value) for name, value in contents.items()})
        outputs[key] = contents
    if snapshot(candidate)["sha256"] != digest: raise ValueError("snapshot changed during collection")
    target = evaluation/"results"; target.mkdir(mode=0o700, exist_ok=False)
    for key, contents in outputs.items():
        (target/key).mkdir()
        for name, value in contents.items():
            path = target/key/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(value)
    with (evaluation/"execution.json").open("xb") as stream: stream.write(encode(receipt))
    return receipt
