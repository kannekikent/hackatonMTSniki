"""Register immutable C06 baselines in the existing project catalogue."""

from pathlib import Path
import shutil
from tempfile import mkdtemp

from psycopg.types.json import Jsonb

from benchmark.final_bundle import commitment, verify_bundle
from benchmark.final_catalog import ROOT
from benchmark.final_execution import prepare
from benchmark.safe_io import MAX_META, read_bytes, read_json, sha256, snapshot
from data_platform.materialize_final import materialize
from final_tasks import final_acceptance, final_tasks
from workspace import git


def checked_bundle(bundle, state):
    bundle = bundle.absolute()
    if (bundle.resolve(strict=True) != bundle or ROOT in bundle.parents or bundle in (ROOT, *ROOT.parents)
            or bundle == state or state in bundle.parents or bundle in state.parents
            or bundle.stat().st_mode & 0o077):
        raise ValueError("C06 runtime bundle must be separate and private")
    _, index, tree, _ = verify_bundle(bundle)
    if tree["sha256"] != commitment()["tree_sha256"] or set(index["tasks"]) != set(final_tasks()):
        raise ValueError("C06 runtime commitment mismatch")
    return bundle, tree["sha256"]


def register_all(db, state, bundle):
    bundle, bundle_sha = checked_bundle(bundle, state)
    baselines = read_json(ROOT, "benchmark/final_baselines.json")["tasks"]
    created = []
    try:
        with db.transaction():
            for task_id, spec in final_tasks().items():
                row = db.execute("SELECT * FROM mts.registered_projects WHERE project_id = %s",
                                 (task_id,)).fetchone()
                if row:
                    verify_registration(row, task_id, state)
                    if Path(row["evaluation_dir"]).parent.parent != state or row["materialization"]["bundle_sha256"] != bundle_sha:
                        raise ValueError("C06 already registered with a different evaluator")
                    continue
                area = Path(mkdtemp(prefix="final-baseline-", dir=state))
                created.append(area)
                repo, evaluation = area / "repo", area / "evaluation"
                meta = materialize(task_id, repo)
                expected = baselines[task_id]
                if (meta["task_id"] != task_id or meta["project_id"] != spec["project_id"]
                        or meta["base_commit"] != expected["base_commit"]
                        or meta["baseline"]["sha256"] != expected["baseline_sha256"]
                        or len(meta["baseline"]["files"]) != expected["file_count"]
                        or git(repo, "rev-parse", "HEAD").decode().strip() != expected["base_commit"]):
                    raise ValueError("C06 baseline does not match public commitment")
                policy = prepare(task_id, repo, evaluation, bundle)
                if policy["baseline"]["files"] != meta["baseline"]["files"] or policy["baseline"]["modes"] != meta["baseline"]["modes"]:
                    raise ValueError("C06 policy baseline mismatch")
                meta.update(bundle_sha256=bundle_sha, policy_sha256=sha256(read_bytes(evaluation, "policy.json", MAX_META)))
                db.execute("""
                    INSERT INTO mts.registered_projects
                        (project_id, title, description, base_repo, base_commit_sha, evaluation_dir,
                         allowed_paths, acceptance, evaluation_task, materialization)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (task_id, spec["title"], spec["description"], str(repo), meta["base_commit"], str(evaluation),
                      spec["allowed_paths"], list(final_acceptance(spec)), task_id, Jsonb(meta)))
    except BaseException:
        for area in created:
            shutil.rmtree(area)
        raise
    return {task_id: baselines[task_id]["base_commit"] for task_id in final_tasks()}


def verify_registration(row, task_id, state, guard=lambda: None):
    guard()
    meta = row["materialization"]
    repo, evaluation = Path(row["base_repo"]), Path(row["evaluation_dir"])
    spec = final_tasks()[task_id]
    expected = read_json(ROOT, "benchmark/final_baselines.json")["tasks"][task_id]
    if (repo.parent.parent != state or evaluation != repo.parent / "evaluation"
            or repo.name != "repo" or repo.resolve(strict=True) != repo
            or evaluation.resolve(strict=True) != evaluation or row["project_id"] != task_id
            or row["evaluation_task"] != task_id or meta["task_id"] != task_id
            or meta["project_id"] != spec["project_id"] or tuple(row["allowed_paths"]) != tuple(spec["allowed_paths"])
            or row["base_commit_sha"] != expected["base_commit"] or meta["base_commit"] != expected["base_commit"]
            or meta["baseline"]["sha256"] != expected["baseline_sha256"]
            or snapshot(repo) != meta["baseline"]
            or git(repo, "rev-parse", "HEAD", guard=guard).decode().strip() != expected["base_commit"]):
        raise ValueError("invalid C06 baseline binding")
    raw = read_bytes(evaluation, "policy.json", MAX_META)
    policy = read_json(evaluation, "policy.json")
    if (sha256(raw) != meta["policy_sha256"] or policy["task_id"] != task_id
            or policy["allow_fixture_evidence"] is not False or policy["bundle_sha256"] != meta["bundle_sha256"]
            or policy["baseline"]["files"] != meta["baseline"]["files"]
            or policy["baseline"]["modes"] != meta["baseline"]["modes"]):
        raise ValueError("invalid C06 policy binding")
    guard()
    return policy
