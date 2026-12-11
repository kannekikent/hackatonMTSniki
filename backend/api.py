from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, StringConstraints

from contracts.types import EventKind, Role, Status
from final_tasks import final_tasks
from projects import registered_projects
from worker import append_event, ensure_transition


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message


class ErrorView(BaseModel):
    code: str
    message: str


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
    project_id: Annotated[str, StringConstraints(max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")]


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "reject"]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=10000)]


class ProjectView(BaseModel):
    project_id: str
    title: str
    description: str


class TaskView(BaseModel):
    task_id: UUID
    title: str
    description: str
    project_id: str
    status: Status
    run_id: UUID | None
    created_at: datetime
    updated_at: datetime
    comment: str | None


class OutcomeView(BaseModel):
    succeeded: bool
    role: Role | None


class ResultView(BaseModel):
    outcome: OutcomeView
    receipt_id: str | None
    report_path: str | None
    metrics: dict[str, float]
    commit_sha: str | None
    base_commit_sha: str | None
    artifact_ids: list[UUID]
    error: str | None


class RunView(BaseModel):
    run_id: UUID
    task_id: UUID
    role: Role | None
    status: Status
    started_at: datetime
    finished_at: datetime | None
    result: ResultView | None


class EventView(BaseModel):
    seq: int
    at: datetime
    kind: EventKind
    message: str
    data: dict


class EventPage(BaseModel):
    items: list[EventView]
    next_after: int


class ArtifactView(BaseModel):
    artifact_id: UUID
    name: str
    media_type: str
    size_bytes: int
    sha256: str


class Projects(BaseModel):
    items: list[ProjectView]


class Tasks(BaseModel):
    items: list[TaskView]


class Artifacts(BaseModel):
    items: list[ArtifactView]


Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2147483647)]
Cursor = Annotated[int, Query(ge=0, le=9223372036854775807)]
ACTIVE = (Status.QUEUED, Status.ROUTING, Status.RUNNING, Status.VALIDATING)
TASK_VIEW = """
    SELECT t.task_id, t.title, t.description, t.project_id, t.status, r.run_id,
           t.created_at, t.updated_at, c.body AS comment
    FROM mts.tasks t
    LEFT JOIN mts.runs r USING (task_id)
    LEFT JOIN mts.comments c ON c.task_id = t.task_id AND c.kind = 'tracker'
"""

router = APIRouter(prefix="/api/v1", responses={
    400: {"model": ErrorView},
    404: {"model": ErrorView},
    409: {"model": ErrorView},
    503: {"model": ErrorView},
    "4XX": {"model": ErrorView},
})


def get_task(db, task_id: UUID):
    row = db.execute(TASK_VIEW + "WHERE t.task_id = %s", (task_id,)).fetchone()
    if row is None:
        raise ApiError(404, "task_not_found", "Task not found.")
    return row


def get_run(db, run_id: UUID):
    row = db.execute("""
        SELECT run_id, task_id, role, status, started_at, finished_at, result
        FROM mts.runs WHERE run_id = %s
    """, (run_id,)).fetchone()
    if row is None:
        raise ApiError(404, "run_not_found", "Run not found.")
    return row


@router.get("/projects", response_model=Projects)
def projects(request: Request, limit: Limit = 100, offset: Offset = 0):
    items = [
        ProjectView(project_id=p.project_id, title=p.title, description=p.description)
        for p in registered_projects(request.app.state.database, request.app.state.projects).values()
        if p.runnable
    ]
    items.sort(key=lambda project: project.project_id)
    return {"items": items[offset:offset + limit]}


@router.post("/tasks", status_code=201, response_model=TaskView)
def create_task(request: Request, body: TaskInput):
    if "\x00" in body.title or "\x00" in body.description:
        raise ApiError(400, "invalid_input", "Task text contains an unsupported character.")
    project = request.app.state.projects.get(body.project_id)
    if project and project.needs_registration:
        project = registered_projects(request.app.state.database, {project.project_id: project})[project.project_id]
    if project is None:
        raise ApiError(404, "project_not_found", "Project not found.")
    if not project.runnable:
        raise ApiError(409, "project_unavailable", "The project is not ready for execution.")
    task_id = uuid4()
    spec = final_tasks().get(project.project_id)
    title, description = (spec["title"], spec["description"]) if spec else (body.title, body.description)
    with request.app.state.database.connect(row_factory=dict_row) as db:
        db.execute("""
            INSERT INTO mts.tasks
                (task_id, project_id, title, description, allowed_paths, acceptance, base_commit_sha)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (task_id, project.project_id, title, description,
              list(project.allowed_paths), list(project.acceptance), project.base_commit_sha))
        return get_task(db, task_id)


@router.get("/tasks", response_model=Tasks)
def tasks(request: Request, limit: Limit = 50, offset: Offset = 0,
          status: Status | None = None, project_id: Annotated[str | None, Query(
              max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$",
          )] = None):
    status_value = status.value if status else None
    with request.app.state.database.connect(row_factory=dict_row) as db:
        rows = db.execute(TASK_VIEW + """
            WHERE (%s::text IS NULL OR t.status = %s)
              AND (%s::text IS NULL OR t.project_id = %s)
            ORDER BY t.created_at DESC, t.task_id DESC LIMIT %s OFFSET %s
        """, (status_value, status_value, project_id, project_id, limit, offset)).fetchall()
        return {"items": rows}


@router.get("/tasks/{task_id}", response_model=TaskView)
def task(request: Request, task_id: UUID):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        return get_task(db, task_id)


@router.get("/runs/{run_id}", response_model=RunView)
def run(request: Request, run_id: UUID):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        return get_run(db, run_id)


@router.get("/runs/{run_id}/events", response_model=EventPage)
def events(request: Request, run_id: UUID, after: Cursor = 0, limit: Limit = 100):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        get_run(db, run_id)
        rows = db.execute("""
            SELECT seq, at, kind, message, data FROM mts.events
            WHERE run_id = %s AND seq > %s ORDER BY seq LIMIT %s
        """, (run_id, after, limit)).fetchall()
    return {"items": rows, "next_after": rows[-1]["seq"] if rows else after}


@router.get("/runs/{run_id}/artifacts", response_model=Artifacts)
def artifacts(request: Request, run_id: UUID, limit: Limit = 100, offset: Offset = 0):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        get_run(db, run_id)
        rows = db.execute("""
            SELECT artifact_id, name, media_type, size_bytes, sha256 FROM mts.artifacts
            WHERE run_id = %s ORDER BY created_at, artifact_id LIMIT %s OFFSET %s
        """, (run_id, limit, offset)).fetchall()
    return {"items": rows}


@router.get("/runs/{run_id}/artifacts/{artifact_id}", response_class=Response,
            responses={200: {"content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"},
            }}}})
def artifact(request: Request, run_id: UUID, artifact_id: UUID):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        row = db.execute("""
            SELECT name, content FROM mts.artifacts WHERE run_id = %s AND artifact_id = %s
        """, (run_id, artifact_id)).fetchone()
    if row is None:
        raise ApiError(404, "artifact_not_found", "Artifact not found.")
    return Response(bytes(row["content"]), media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["name"], safe=""),
        "X-Content-Type-Options": "nosniff",
    })


@router.post("/tasks/{task_id}/cancel", status_code=202, response_model=TaskView)
def cancel(request: Request, task_id: UUID):
    with request.app.state.database.connect(row_factory=dict_row) as db:
        row = db.execute("SELECT status FROM mts.tasks WHERE task_id = %s FOR UPDATE",
                         (task_id,)).fetchone()
        if row is None:
            raise ApiError(404, "task_not_found", "Task not found.")
        if Status(row["status"]) not in ACTIVE:
            raise ApiError(409, "invalid_transition", "Task can no longer be cancelled.")
        db.execute("""
            UPDATE mts.tasks SET cancel_requested_at = clock_timestamp(), updated_at = clock_timestamp()
            WHERE task_id = %s AND cancel_requested_at IS NULL
        """, (task_id,))
        return get_task(db, task_id)


@router.post("/tasks/{task_id}/review", response_model=TaskView)
def review(request: Request, task_id: UUID, body: ReviewInput):
    if "\x00" in body.comment:
        raise ApiError(400, "invalid_input", "Comment contains an unsupported character.")
    with request.app.state.database.connect(row_factory=dict_row) as db:
        locked = db.execute("""
            SELECT t.status, r.run_id, r.status AS run_status FROM mts.tasks t
            LEFT JOIN mts.runs r USING (task_id) WHERE t.task_id = %s FOR UPDATE OF t
        """, (task_id,)).fetchone()
        if locked is None:
            raise ApiError(404, "task_not_found", "Task not found.")
        if locked["status"] != Status.READY or locked["run_status"] != Status.READY:
            raise ApiError(409, "invalid_transition", "Task is not ready for review.")
        target = Status.ACCEPTED if body.decision == "accept" else Status.REJECTED
        ensure_transition(Status.READY, target)
        db.execute("""
            UPDATE mts.tasks SET status = %s, updated_at = clock_timestamp() WHERE task_id = %s
        """, (target.value, task_id))
        db.execute("UPDATE mts.runs SET status = %s WHERE run_id = %s",
                   (target.value, locked["run_id"]))
        db.execute("""
            INSERT INTO mts.comments (comment_id, task_id, kind, body) VALUES (%s, %s, 'review', %s)
        """, (uuid4(), task_id, body.comment or f"Result {target.value}."))
        append_event(db, locked["run_id"], "status", "Human review recorded.", {"status": target.value})
        return get_task(db, task_id)
