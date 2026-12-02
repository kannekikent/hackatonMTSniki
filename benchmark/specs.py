"""Validators for C01/C02 metadata and the existing v1 JSON boundary."""
import json
import math
import re
from pathlib import Path
from uuid import UUID

from contracts.types import Task

ROOT = Path(__file__).parents[1]
TASK_FIELDS = {"title", "description", "project_id", "allowed_paths", "acceptance"}


def load_catalog():
    return json.loads((ROOT / "benchmark" / "tasks" / "dev.json").read_text())


def relative_path(path, directory=False):
    """Strict relative POSIX spelling. Filesystem containment remains B's gate duty."""
    if not isinstance(path, str) or not path or "\\" in path or ":" in path or "\x00" in path:
        raise ValueError("unsafe POSIX path")
    parts = path[:-1].split("/") if directory and path.endswith("/") else path.split("/")
    if any(p in ("", ".", "..", ".git") for p in parts) or any(ord(c) < 32 for c in path):
        raise ValueError("unsafe path segment")
    if directory and not path.endswith("/"):
        raise ValueError("allowed root must end in /")
    return path


def validate_catalog(catalog):
    if set(catalog) != {"spec_version", "tasks"} or catalog["spec_version"] != "1.0":
        raise ValueError("catalog version/fields")
    if not isinstance(catalog["tasks"], list) or not catalog["tasks"]:
        raise ValueError("empty task catalog")
    seen = set()
    roles = {"ads-analytics": "analyst", "ads-etl": "engineer", "ads-ml": "ml_engineer"}
    for entry in catalog["tasks"]:
        if set(entry) != {"eval_id", "phase", "status", "expected_role", "task", "initial_state",
                          "expected_artifacts", "verification"}:
            raise ValueError("descriptor fields")
        eval_id = entry["eval_id"]
        if not re.fullmatch(r"dev-(analytics|etl|ml)-\d{3}", eval_id) or eval_id in seen:
            raise ValueError("invalid or duplicate eval ID")
        seen.add(eval_id)
        if entry["phase"] != "dev" or entry["status"] not in ("design_only", "runnable"):
            raise ValueError("catalog contains public dev tasks only")
        task = entry["task"]
        if set(task) != TASK_FIELDS or task["project_id"] not in roles:
            raise ValueError("runtime Task fields/project")
        if entry["expected_role"] != roles[task["project_id"]]:
            raise ValueError("trusted role mapping")
        for field in ("title", "description"):
            if not isinstance(task[field], str) or not task[field].strip():
                raise ValueError("empty task text")
        if not task["acceptance"] or any(not isinstance(s, str) or not s.strip() for s in task["acceptance"]):
            raise ValueError("missing acceptance")
        project_file = ROOT / "data_platform" / "projects" / task["project_id"] / "project.json"
        project = json.loads(project_file.read_text())
        if entry["status"] != project["status"]:
            raise ValueError("task and project readiness differ")
        if task["allowed_paths"] != project["allowed_paths"]:
            raise ValueError("allowed paths differ from project policy")
        for path in task["allowed_paths"]:
            relative_path(path, directory=True)
        if not entry["expected_artifacts"] or entry["expected_artifacts"] != project["expected_artifacts"]:
            raise ValueError("missing or inconsistent artifacts")
        for path in entry["expected_artifacts"]:
            relative_path(path)
            if not any(path.startswith(root) for root in task["allowed_paths"]):
                raise ValueError("artifact outside allowed paths")
        initial = entry["initial_state"]
        for field in ("template_spec", "fixture"):
            relative_path(initial[field])
            if not (ROOT / initial[field]).is_file():
                raise ValueError("missing initial state input")
        if initial["template_spec"] != str(project_file.relative_to(ROOT)):
            raise ValueError("wrong template")
        if initial["baseline_stage"] != project["implementation_stage"]:
            raise ValueError("wrong implementation stage")
        for field in ("description", "input_variant"):
            if not initial[field]:
                raise ValueError("missing initial condition")
        verify = entry["verification"]
        if not verify["method"] or not verify["checks"] or not all(verify["checks"]):
            raise ValueError("empty independent checks")


def runtime_task(entry, runtime_id):
    """B supplies the runtime UUID; evaluator role/ID/answers stay out of Task."""
    if str(UUID(runtime_id)) != runtime_id:
        raise ValueError("runtime task ID must be canonical UUID")
    task = entry["task"]
    return Task(task_id=runtime_id, title=task["title"], description=task["description"],
                project_id=task["project_id"], allowed_paths=tuple(task["allowed_paths"]),
                acceptance=tuple(task["acceptance"]))


def validate_grade_result(result):
    """Validate the existing v1 JSON boundary, without granting a GateReceipt."""
    if not isinstance(result, dict) or set(result) != {"passed", "checks", "metrics"}:
        raise ValueError("grader result fields")
    if type(result["passed"]) is not bool or not isinstance(result["checks"], list):
        raise ValueError("grader result types")
    names = set()
    for check in result["checks"]:
        if (not isinstance(check, dict) or set(check) != {"name", "passed", "detail"}
                or not isinstance(check["name"], str) or not check["name"]
                or check["name"] in names or type(check["passed"]) is not bool
                or not isinstance(check["detail"], str)):
            raise ValueError("invalid/duplicate check")
        names.add(check["name"])
    expected = bool(result["checks"]) and all(c["passed"] for c in result["checks"])
    if result["passed"] != expected:
        raise ValueError("passed must be nonempty conjunction of checks")
    if not isinstance(result["metrics"], dict):
        raise ValueError("metrics object required")
    for name, value in result["metrics"].items():
        if (not isinstance(name, str) or not name or type(value) not in (int, float)
                or not math.isfinite(value)):
            raise ValueError("metric must be a finite JSON number")
