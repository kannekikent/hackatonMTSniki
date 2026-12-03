"""Task-bound C03 ETL policy and pinned raw input bundles."""
import os
from benchmark.safe_io import MAX_DATA, MAX_META, read_bytes, sha256, decode_json, root_fd, snapshot
from data_platform.fixture import encode
from data_platform.etl_data import RAW_NAMES

TASK_ID = "dev-etl-001"
PROJECT_ID = "ads-etl"
CASE_ORDER = ("primary", "repeat", "shuffled", "variant", "empty", "conflict")
ALLOWED = ["src/", "artifacts/", "reports/"]


def bundle_hash(files):
    return sha256(encode({name: sha256(value) for name, value in sorted(files.items())}))


def policy(root):
    raw = read_bytes(root, "policy.json", MAX_META)
    value = decode_json(raw)
    if (value["version"] != "c03-etl-v1" or value["task_id"] != TASK_ID or value["project_id"] != PROJECT_ID
            or value["allowed_paths"] != ALLOWED or value["case_order"] != list(CASE_ORDER)
            or set(value["cases"]) != set(CASE_ORDER)):
        raise ValueError("ETL policy identity")
    for key in CASE_ORDER:
        case = value["cases"][key]
        if (set(case["files"]) != set(RAW_NAMES) or case["expected_exit_code"] != (2 if key == "conflict" else 0)
                or type(case["expected_exit_code"]) is not int
                or case["state_source_case"] != ("primary" if key == "repeat" else None)):
            raise ValueError("ETL case semantics")
    return value, sha256(raw)


def inputs(root, case):
    result = {}
    for name in RAW_NAMES:
        entry = case["files"][name]
        raw = read_bytes(root, entry["path"], MAX_DATA)
        if sha256(raw) != entry["sha256"]: raise ValueError("ETL input hash")
        result[name] = raw
    if bundle_hash(result) != case["input_sha256"]: raise ValueError("ETL bundle hash")
    return result


def output_files(root):
    # snapshot() intentionally excludes .git for educational repos, not output volumes.
    with root_fd(root) as fd:
        try: os.stat(".git", dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError("Git metadata is forbidden in ETL outputs")
    return snapshot(root)["files"]
