from dataclasses import dataclass
import json
import os
from pathlib import Path, PurePosixPath
import re

from final_tasks import final_acceptance, final_tasks


FIXTURE_ID = "b02-smoke"
PROJECTS_DIRECTORY = Path(__file__).resolve().parents[1] / "data_platform" / "projects"


@dataclass(frozen=True)
class Project:
    project_id: str
    title: str
    description: str
    allowed_paths: tuple[str, ...]
    acceptance: tuple[str, ...]
    base_commit_sha: str | None
    runnable: bool
    needs_registration: bool = False


def load_projects(directory: Path = PROJECTS_DIRECTORY) -> dict[str, Project]:
    projects = {}
    for path in sorted(directory.glob("*/project.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        project_id = spec["project_id"]
        if path.parent.name != project_id or project_id == FIXTURE_ID:
            raise ValueError(f"Invalid project manifest: {path}")
        allowed = spec["allowed_paths"]
        checks = spec.get("acceptance", spec.get("independent_checks", []))
        if not isinstance(allowed, list) or not isinstance(checks, list):
            raise ValueError(f"Invalid project policy arrays: {path}")
        base = spec.get("base_commit_sha")
        runnable = spec["status"] == "ready"
        if runnable and (
            not isinstance(base, str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", base)
            or not allowed or not checks or any(not valid_root(item) for item in allowed)
            or any(not isinstance(item, str) or not item.strip() for item in checks)
        ):
            raise ValueError(f"Incomplete runnable project manifest: {path}")
        projects[project_id] = Project(
            project_id, spec.get("title", project_id),
            spec.get("description", "Синтетический рекламный проект"),
            tuple(allowed), tuple(checks), base, runnable, spec.get("status") == "runnable",
        )
    if directory == PROJECTS_DIRECTORY:
        for task_id, spec in final_tasks().items():
            projects[task_id] = Project(task_id, spec["title"], spec["description"],
                                        tuple(spec["allowed_paths"]), final_acceptance(spec), None, False, True)
    if os.environ.get("B02_FIXTURE_MODE") == "1":
        projects[FIXTURE_ID] = Project(
            FIXTURE_ID, "B02 — тестовая очередь", "Учебная фикстура без запуска агента",
            ("reports/",), ("Проверяется только состояние очереди",), None, True,
        )
    return projects


def valid_root(value: str) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and all(
        part not in {"", ".", "..", ".git"} for part in value.removesuffix("/").split("/")
    )


def registered_projects(settings, projects: dict[str, Project]) -> dict[str, Project]:
    if not any(project.needs_registration for project in projects.values()):
        return projects
    from psycopg.rows import dict_row

    with settings.connect(row_factory=dict_row) as db:
        rows = db.execute("""
            SELECT project_id, title, description, allowed_paths, acceptance, base_commit_sha
            FROM mts.registered_projects
        """).fetchall()
    result = projects.copy()
    for row in rows:
        project = projects.get(row["project_id"])
        if project is None or not project.needs_registration:
            continue
        result[project.project_id] = Project(
            project.project_id, row["title"], row["description"],
            tuple(row["allowed_paths"]), tuple(row["acceptance"]), row["base_commit_sha"], True,
        )
    return result
