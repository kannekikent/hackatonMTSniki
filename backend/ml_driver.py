"""Private C05 phase execution and public ML ToolPort projections."""
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from benchmark.ml_execution import runtime_files, stage_model, write_files
from benchmark.ml_protocol import CASE_ORDER, PREDICT_ARTIFACTS, TRAIN_ARTIFACTS, TRAIN_INPUTS
from benchmark.safe_io import MAX_DATA, MAX_METRICS, decode_json, read_bytes, sha256, snapshot
from sandbox import ML_ARGV, ML_FILES, SandboxError

PUBLIC_TRAIN = ["src/train.py", "--data-dir", "data", "--output-dir", "artifacts", "--report-dir", "reports"]
PUBLIC_PREDICT = ["src/predict.py", "--model", "artifacts/model.json", "--features",
                  "data/test_features.csv", "--output", "artifacts/predictions.csv"]
MODEL = "artifacts/model.json"
MODEL_KEYS = {
    "version", "config", "features", "derived_features", "fit_ids_sha256", "fit_rows", "train_prevalence",
    "vocabulary", "weights", "intercept", "preprocessor_fit_ids_sha256", "preprocessor_fit_rows",
}


def valid_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def model_digest(raw):
    """Validate bounded data before inference; C05 separately verifies fitted values."""
    try:
        model = decode_json(raw)
    except RecursionError:
        raise ValueError("invalid_ml_model") from None
    if not isinstance(model, dict) or set(model) != MODEL_KEYS or model["version"] != "c04-model-v1":
        raise ValueError("invalid_ml_model")
    if any(not valid_sha(model[key]) for key in ("fit_ids_sha256", "preprocessor_fit_ids_sha256")):
        raise ValueError("invalid_ml_model")
    if any(type(model[key]) is not int or model[key] < 0 for key in ("fit_rows", "preprocessor_fit_rows")):
        raise ValueError("invalid_ml_model")
    if not isinstance(model["weights"], list):
        raise ValueError("invalid_ml_model")
    for value in [*model["weights"], model["intercept"], model["train_prevalence"]]:
        if type(value) not in (int, float) or not -1e100 <= value <= 1e100 or not math.isfinite(value):
            raise ValueError("invalid_ml_model")
    return sha256(raw)


def expose_projection(root):
    # The outer phase attempt remains owner-only. Docker mounts just these bytes.
    for path in (root, *root.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)


def save_outputs(root, files, phase):
    if set(files) != ML_FILES[phase].keys():
        raise ValueError("missing_ml_outputs")
    write_files(root, files)
    for name in files:
        (root / name).chmod(0o400)


def execute_cases(sandbox, frozen, private, staged, attempt, guard, progress):
    results, jobs = {}, []
    if tuple(staged) != CASE_ORDER:
        raise ValueError("invalid_ml_case_order")
    for case in CASE_ORDER:
        result = {}
        for phase in ("train", "predict"):
            guard()
            root = Path(staged[case][phase + "_runtime_dir"])
            expose_projection(root)
            record = {"case": case, "phase": phase}
            progress(phase, "started")
            completed = sandbox.execute_ml(root, staged[case][phase + "_argv"],
                                           phase=phase, guard=guard, audit=record)
            if completed.exit_code != 0:
                raise SandboxError("ml_phase_failed")
            output = attempt / (case + "-" + phase + "-outputs")
            save_outputs(output, completed.files, phase)
            result.update({phase + "_runtime_dir": root, phase + "_output_dir": output,
                           phase + "_exit_code": completed.exit_code})
            jobs.append(record)
            progress(phase, "finished")
            if phase == "train":
                expected = model_digest(read_bytes(output, MODEL, MAX_METRICS))
                predict_root = Path(staged[case]["predict_runtime_dir"])
                if stage_model(frozen, private, case, output, predict_root) != expected:
                    raise ValueError("ml_model_handoff")
                if model_digest(read_bytes(predict_root, "model/model.json", MAX_METRICS)) != expected:
                    raise ValueError("ml_model_handoff")
        results[case] = result
    return results, jobs


def source_revision(candidate):
    return {path: digest for path, digest in snapshot(candidate)["files"].items()
            if path.startswith(("src/", "schemas/"))}


def public_phase(candidate, sandbox, phase, guard, timeout, trained):
    revision = source_revision(candidate)
    model = None
    if phase == "predict":
        model = read_bytes(candidate, MODEL, MAX_METRICS)
        if trained != (revision, model_digest(model)):
            raise ValueError("ml_model_requires_training")
    names = TRAIN_INPUTS if phase == "train" else ("test_features.csv",)
    files = {name: read_bytes(candidate, "data/" + name, MAX_DATA) for name in names}
    with TemporaryDirectory(prefix="ml-public-", dir=candidate.parent) as temp:
        projection = Path(temp) / phase
        write_files(projection, runtime_files(candidate, files, phase, model))
        expose_projection(projection)
        completed = sandbox.execute_ml(projection, ML_ARGV[phase], phase=phase, guard=guard, deadline=timeout)
    if source_revision(candidate) != revision:
        raise ValueError("ml_source_changed")
    return completed, revision


def verify_ml_evidence(receipt, policy_hash):
    from benchmark.ml_protocol import PROJECT_ID, TASK_ID

    if (receipt["version"] != "c05-execution-v1" or receipt["task_id"] != TASK_ID
            or receipt["project_id"] != PROJECT_ID or not valid_sha(policy_hash)
            or receipt["policy_sha256"] != policy_hash
            or receipt["case_order"] != list(CASE_ORDER) or set(receipt["cases"]) != set(CASE_ORDER)):
        raise ValueError("ml_evidence_binding")
    for entry in receipt["cases"].values():
        if not valid_sha(entry["input_sha256"]) or not valid_sha(entry["model_sha256"]):
            raise ValueError("ml_evidence_hash")
        phases = entry["phases"]
        if set(phases) != set(ML_ARGV):
            raise ValueError("ml_evidence_phases")
        for phase, files in (("train", TRAIN_ARTIFACTS), ("predict", PREDICT_ARTIFACTS)):
            step = phases[phase]
            if (type(step["exit_code"]) is not int or step["exit_code"] != 0
                    or step["argv"] != list(ML_ARGV[phase]) or not valid_sha(step["runtime_sha256"])
                    or set(step["files"]) != set(files) or not all(map(valid_sha, step["files"].values()))):
                raise ValueError("ml_phase_evidence")
        if phases["train"]["files"][MODEL] != entry["model_sha256"]:
            raise ValueError("ml_model_handoff")
