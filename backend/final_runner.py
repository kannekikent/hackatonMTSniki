"""Run C06 phases with the platform's guarded Docker runner and output collection."""

from pathlib import Path
import math
import re
from tempfile import TemporaryDirectory
import time

from benchmark.final_bundle import load_case
from benchmark.final_driver import copy_outputs, write_artifact
from benchmark.final_execution import artifact_limit, argv_for, collect, phases, runtime
from benchmark.ml_execution import hashes, write_files
from benchmark.safe_io import MAX_DATA, MAX_METRICS, decode_json, read_bytes, sha256, snapshot
from ml_driver import expose_projection, source_revision
from sandbox import Execution, READ_ETL_OUTPUTS, SandboxError


TOOL_TIMEOUT = {"run": 30, "train": 120, "predict": 30}
FILE_CAP = 2 * 1024 * 1024
PREDICTIONS = "artifacts/predictions.csv"
MODEL = "artifacts/model.json"
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")

# Byte-for-byte warm state, supplied only by the trusted coordinator.
SEED_OUTPUT = """from pathlib import Path
for item in Path('/candidate').glob('*/*'):
    relative = item.relative_to('/candidate')
    path = Path('/outputs') / relative
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(item.read_bytes())
"""


def phase_artifacts(spec, phase):
    names = set(spec["artifacts"])
    if phase == "train":
        names.remove(PREDICTIONS)
    elif phase == "predict":
        names = {PREDICTIONS}
    return names


def check_model(raw):
    value = decode_json(raw)
    if not isinstance(value, dict) or not value:
        raise ValueError("invalid C06 model")
    return sha256(raw)


def remaining(guard, limit):
    guard()
    return min(limit, max(0.001, getattr(guard, "deadline", math.inf) - time.monotonic()))


def execute_phase(box, spec, phase, projection, folder, initial, expected_exit, guard, *, limit=120):
    names = phase_artifacts(spec, phase)
    if not set(initial) <= names or any(len(data) > FILE_CAP for data in initial.values()):
        raise ValueError("invalid warm state")
    expose_projection(projection)
    with box.output_volume(guard) as (keeper, mount):
        if initial:
            seed = folder / (phase + "-initial")
            write_files(seed, initial)
            expose_projection(seed)
            exit_code, _ = box._execute(seed, ("python", "-I", "-B", "-c", SEED_OUTPUT), ("--mount", mount),
                                        remaining(guard, 10), guard)
            limits = {path: min(artifact_limit(path), FILE_CAP) for path in initial}
            observed = box._read_output(keeper, READ_ETL_OUTPUTS, limits, "c06", limit=12 * 1024 * 1024, guard=guard)
            if exit_code or observed != initial:
                raise SandboxError("c06_initial_state_failed")
        audit = {}
        code, output = box._execute(projection, tuple(argv_for(spec, phase)), ("--mount", mount),
                                    remaining(guard, min(TOOL_TIMEOUT[phase], limit)), guard, audit=audit)
        limits = {path: min(artifact_limit(path), FILE_CAP) for path in (initial if code == 2 else names)}
        files = box._read_output(keeper, READ_ETL_OUTPUTS, limits, "c06", limit=12 * 1024 * 1024, guard=guard) \
            if code == expected_exit else {}
    return code, output, files, audit


def execute_cases(box, spec, frozen, evaluation, bundle, entries, work, guard, image_id):
    results, previous = {}, {}
    for entry in entries:
        guard()
        case = load_case(bundle, entry)
        case_id = entry["case_id"]
        # The commitment authenticates case names, but never let them control trusted paths.
        if not re.fullmatch(r"[a-z0-9_]{1,48}", case_id):
            raise ValueError("invalid case identity")
        folder = work / case_id
        folder.mkdir(mode=0o700)
        initial = previous[case["state_source_case"]] if case["state_source_case"] else case["preseed"]
        model, outputs, phase_results = None, {}, {}
        for phase in phases(spec["task_id"]):
            if phase != "run":
                initial = {}
            root = folder / (phase + "-runtime")
            write_files(root, runtime(frozen, spec, case, phase, model))
            expected = case["expected_exit_code"]
            code, _, files, audit = execute_phase(box, spec, phase, root, folder, initial, expected, guard)
            if (code != expected or audit["image_id"] != image_id
                    or not re.fullmatch(r"[a-f0-9]{64}", audit["container_id"])):
                raise SandboxError("c06_phase_failed")
            if expected == 2 and files != initial:
                raise SandboxError("c06_error_output_changed")
            stopped = folder / (phase + "-stopped")
            write_files(stopped, files)
            outputs.update(copy_outputs(stopped))
            phase_results[phase] = {
                "runtime_dir": root, "output_dir": stopped, "exit_code": code,
                "before_files": hashes(initial), "job_id": audit["container_id"], "image_id": image_id,
                "duration_seconds": audit["elapsed_s"],
            }
            if phase == "train":
                model = files[MODEL]
                check_model(model)
        results[case_id] = phase_results
        previous[case_id] = outputs
    guard()
    return collect(frozen, evaluation, results)


def public_phase(tools, spec, phase, timeout):
    candidate = tools.path
    revision = source_revision(candidate)
    model = None
    if phase == "train":
        tools.trained_ml = None
    elif phase == "predict":
        model = read_bytes(candidate, MODEL, MAX_METRICS)
        if tools.trained_ml != (revision, check_model(model)):
            raise ValueError("train again before prediction")
    prefix = "data/raw/" if spec["project_id"] == "ads-etl" else "data/"
    inputs = {path.removeprefix(prefix): read_bytes(candidate, path, MAX_DATA)
              for path in snapshot(candidate)["files"] if path.startswith(prefix)}
    with TemporaryDirectory(prefix="c06-public-", dir=candidate.parent) as temp:
        folder = Path(temp)
        projection = folder / "projection"
        write_files(projection, runtime(candidate, spec, {"inputs": inputs}, phase, model))
        code, output, files, _ = execute_phase(tools.sandbox, spec, phase, projection, folder, {}, 0, tools.guard,
                                               limit=timeout)
    if code == 0:
        if source_revision(candidate) != revision:
            raise ValueError("C06 source changed during execution")
        digest = check_model(files[MODEL]) if phase == "train" else None
        for path, content in files.items():
            write_artifact(candidate, path, content)
        if digest is not None:
            tools.trained_ml = revision, digest
    return Execution(code, output, files)
