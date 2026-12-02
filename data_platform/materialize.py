"""Materialize an allowlisted educational Git repository and separate trusted inputs."""
import argparse
import copy
import json
import os
import subprocess
from pathlib import Path

from benchmark.safe_io import MAX_DATA, absolute, read_bytes, root_fd, sha256, snapshot
from data_platform.fixture import FIXTURE, encode
from data_platform.generator import Config, generate
from data_platform.validation import validate

ROOT = Path(__file__).parents[1]
PROJECT = ROOT / "data_platform/projects/ads-analytics"
TEMPLATE = PROJECT / "template"
TEMPLATE_FILES = ("README.md", "src/analyze.py", "tests/test_analysis.py")


def _new_external(path):
    path = absolute(path)
    if path == ROOT or ROOT in path.parents or path in ROOT.parents:
        raise ValueError("destination must be outside the platform repository")
    # Ancestors must already exist and cannot be symlinks.
    with root_fd(path.parent):
        pass
    if path.exists() or path.is_symlink():
        raise ValueError("destination already exists")
    return path


def materialize(destination, evaluation_dir, dataset=FIXTURE, *, allow_fixture_evidence=False,
                challenge_seed=20261203):
    specification = json.loads((PROJECT / "project.json").read_text())
    if (specification["status"] != "runnable" or specification["project_id"] != "ads-analytics"
            or specification["allowed_paths"] != ["src/", "reports/"]
            or specification["template_dir"] != TEMPLATE.relative_to(ROOT).as_posix()):
        raise ValueError("unsupported project manifest")
    destination, evaluation_dir = _new_external(destination), _new_external(evaluation_dir)
    if destination == evaluation_dir or destination in evaluation_dir.parents or evaluation_dir in destination.parents:
        raise ValueError("overlapping destinations")
    dataset = absolute(dataset)
    content = read_bytes(dataset.parent, dataset.name, MAX_DATA)
    from benchmark.safe_io import decode_json
    data = decode_json(content)
    validate(data)
    variant = generate(Config(seed=challenge_seed, impressions=180, users=15, campaigns=5))
    content = encode(data)
    # No recursive directory copying: neither platform internals nor grader are included.
    files = {path: read_bytes(TEMPLATE, path, 1024 * 1024) for path in TEMPLATE_FILES}
    files["data/smoke.json"] = content
    files["schemas/advertising.json"] = (ROOT / "data_platform/schemas/advertising.json").read_bytes()
    if set(files) != set(specification["planned_files"]):
        raise ValueError("materialized files differ from project manifest")
    destination.mkdir()
    for path, value in files.items():
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(value)
    (destination / "reports").mkdir()
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "Synthetic Environment", "GIT_AUTHOR_EMAIL": "synthetic@example.invalid",
           "GIT_COMMITTER_NAME": "Synthetic Environment", "GIT_COMMITTER_EMAIL": "synthetic@example.invalid",
           "GIT_AUTHOR_DATE": "2026-12-01T00:00:00+00:00", "GIT_COMMITTER_DATE": "2026-12-01T00:00:00+00:00"}
    def git(*args):
        return subprocess.check_output(["git", "-c", "core.hooksPath=" + os.devnull,
                                        "-c", "commit.gpgsign=false", *args],
                                       cwd=destination, env=env, stderr=subprocess.PIPE).decode().strip()
    git("init", "--initial-branch=main", "--object-format=sha1")
    git("config", "core.autocrlf", "false")
    git("add", "--", *sorted(files))
    git("commit", "-m", "baseline: advertising volume analysis")
    base_commit = git("rev-parse", "HEAD")
    baseline = snapshot(destination)
    evaluation_dir.mkdir(mode=0o700)
    (evaluation_dir / "source.json").write_bytes(content)
    empty = copy.deepcopy(data)
    for name in ("impressions", "clicks", "events", "rtb_requests"):
        empty["tables"][name] = []
    validate(empty)
    cases = {}
    for name, value in (("primary", data), ("variant", variant), ("empty", empty)):
        relative = "inputs/" + name + ".json"
        target = evaluation_dir / relative
        target.parent.mkdir(exist_ok=True)
        raw = encode(value)
        target.write_bytes(raw)
        cases[name] = {"input": relative, "sha256": sha256(raw),
                       "argv": ["python", "-I", "-B", "src/analyze.py", "--input",
                                "/inputs/" + name + ".json", "--output-dir", "/outputs/" + name]}
    policy = dict(version="c02-analytics-v1", task_id="dev-analytics-001",
                  project_id="ads-analytics", base_commit=base_commit,
                  allowed_paths=specification["allowed_paths"], baseline=baseline,
                  source_sha256=sha256(content), cases=cases,
                  challenge_seed=challenge_seed,
                  allow_fixture_evidence=bool(allow_fixture_evidence))
    (evaluation_dir / "policy.json").write_bytes(encode(policy))
    result = dict(project_id="ads-analytics", base_commit=base_commit,
                  baseline_sha256=baseline["sha256"], source_sha256=sha256(content),
                  allowed_paths=policy["allowed_paths"],
                  expected_artifacts=specification["expected_artifacts"],
                  sandbox_argv=["python", "-I", "-B", "src/analyze.py", "--input",
                                "data/smoke.json", "--output-dir", "reports"])
    (evaluation_dir / "materialization.json").write_bytes(encode(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--evaluation-dir", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=FIXTURE)
    parser.add_argument("--challenge-seed", type=int, default=20261203)
    args = parser.parse_args()
    print(json.dumps(materialize(args.destination, args.evaluation_dir, args.dataset,
                                 challenge_seed=args.challenge_seed), sort_keys=True))


if __name__ == "__main__":
    main()
