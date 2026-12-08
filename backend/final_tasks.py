"""Public C06 task configuration shared by the API and the trusted worker."""

from functools import cache
import json
from pathlib import Path


MANIFEST = Path(__file__).resolve().parents[1] / "benchmark/final_manifest.json"


@cache
def final_tasks():
    manifest = json.loads(MANIFEST.read_bytes())
    tasks = {item["task_id"]: item for item in manifest["tasks"]}
    expected = {f"final-{family}-{number:03}" for family in ("analytics", "etl", "ml") for number in range(1, 6)}
    if manifest["version"] != "c06-final-v1" or set(tasks) != expected or len(manifest["tasks"]) != len(expected):
        raise ValueError("invalid C06 public manifest")
    return tasks


def final_acceptance(spec):
    return (
        "Implement the requirements in the protected public task.json and README.md.",
        "Run the task-specific public commands and tests in the checkout.",
        "Generate " + ", ".join(spec["artifacts"]) + " using the documented output formats.",
    )


def matches_path(path, root):
    return path.startswith(root) if root.endswith("/") else path == root
