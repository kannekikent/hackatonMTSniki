"""Create the C03 ads-etl repository and an entirely separate trusted evaluator store."""
import argparse
import copy
import json
from pathlib import Path

from benchmark.etl_protocol import ALLOWED, CASE_ORDER, PROJECT_ID, TASK_ID, bundle_hash
from benchmark.safe_io import MAX_DATA, decode_json, read_bytes, sha256, snapshot
from data_platform.educational_git import initial_commit
from data_platform.etl_data import raw_files
from data_platform.fixture import FIXTURE, encode
from data_platform.generator import Config, generate
from data_platform.materialize import ROOT, _new_external
from data_platform.validation import validate

PROJECT = ROOT / "data_platform/projects/ads-etl"
TEMPLATE = PROJECT / "template"
TEMPLATE_FILES = ("README.md", "src/pipeline.py", "src/normalize.py", "tests/test_pipeline.py")


def materialize(destination, evaluation_dir, dataset=FIXTURE, *, challenge_seed=20261204,
                allow_fixture_evidence=False):
    spec = json.loads((PROJECT / "project.json").read_text(encoding="utf-8"))
    if spec["status"] != "runnable" or spec["allowed_paths"] != ALLOWED: raise ValueError("ETL project policy")
    destination, evaluation = _new_external(destination), _new_external(evaluation_dir)
    if destination == evaluation or destination in evaluation.parents or evaluation in destination.parents:
        raise ValueError("overlapping roots")
    dataset = Path(dataset).absolute()
    data = decode_json(read_bytes(dataset.parent, dataset.name, MAX_DATA)); validate(data)
    variant = generate(Config(seed=challenge_seed, impressions=180, users=15, campaigns=5))
    # If caller supplied a truly empty dataset, still build a meaningful conflict input.
    conflict_source = data if data["tables"]["impressions"] else variant
    empty = copy.deepcopy(data)
    for table in ("impressions", "clicks", "rtb_requests", "events"): empty["tables"][table] = []
    bundles = {"primary": raw_files(data), "repeat": raw_files(data),
               "shuffled": raw_files(data, shuffled=True), "variant": raw_files(variant),
               "empty": raw_files(empty), "conflict": raw_files(conflict_source, conflict=True)}
    files = {path: read_bytes(TEMPLATE, path, 1024*1024) for path in TEMPLATE_FILES}
    files.update({"data/raw/" + name: raw for name, raw in bundles["primary"].items()})
    files["schemas/advertising.json"] = read_bytes(ROOT, "data_platform/schemas/advertising.json", MAX_DATA)
    if set(files) != set(spec["planned_files"]): raise ValueError("ETL materialization allowlist")
    destination.mkdir()
    for path, content in files.items():
        target = destination/path; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    for directory in ("artifacts", "reports"): (destination/directory).mkdir()
    base = initial_commit(destination, files, "baseline: advertising CSV JSON ETL")
    baseline = snapshot(destination)
    evaluation.mkdir(mode=0o700)
    source = encode(data); (evaluation/"source.json").write_bytes(source)
    cases = {}
    for case_id in CASE_ORDER:
        entries = {}
        for name, content in bundles[case_id].items():
            relative = f"inputs/{case_id}/{name}"; target = evaluation/relative
            target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
            entries[name] = dict(path=relative, sha256=sha256(content))
        cases[case_id] = dict(files=entries, input_sha256=bundle_hash(bundles[case_id]),
                              expected_exit_code=2 if case_id == "conflict" else 0,
                              state_source_case="primary" if case_id == "repeat" else None,
                              argv=["python", "-I", "-B", "src/pipeline.py", "--input-dir", f"/inputs/{case_id}",
                                    "--output-dir", "/outputs/artifacts", "--report-dir", "/outputs/reports"])
    value = dict(version="c03-etl-v1", task_id=TASK_ID, project_id=PROJECT_ID, base_commit=base,
                 baseline=baseline, allowed_paths=ALLOWED, source_sha256=sha256(source),
                 primary_input_sha256=bundle_hash(bundles["primary"]), challenge_seed=challenge_seed,
                 case_order=list(CASE_ORDER), cases=cases, allow_fixture_evidence=bool(allow_fixture_evidence))
    (evaluation/"policy.json").write_bytes(encode(value))
    result = dict(project_id=PROJECT_ID, base_commit=base, source_sha256=sha256(source),
                  baseline_sha256=baseline["sha256"], allowed_paths=ALLOWED,
                  primary_input_sha256=value["primary_input_sha256"], expected_artifacts=spec["expected_artifacts"],
                  sandbox_argv=["python", "-I", "-B", "src/pipeline.py", "--input-dir", "data/raw",
                                "--output-dir", "artifacts", "--report-dir", "reports"])
    (evaluation/"materialization.json").write_bytes(encode(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--evaluation-dir", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=FIXTURE)
    parser.add_argument("--challenge-seed", type=int, default=20261204)
    args = parser.parse_args()
    print(json.dumps(materialize(args.destination, args.evaluation_dir, args.dataset, challenge_seed=args.challenge_seed), sort_keys=True))


if __name__ == "__main__": main()
