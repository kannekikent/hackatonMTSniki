from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

class Role(str, Enum):
    ANALYST = "analyst"
    ENGINEER = "engineer"
    ML_ENGINEER = "ml_engineer"

class Status(str, Enum):
    QUEUED = "queued"
    ROUTING = "routing"
    RUNNING = "running"
    VALIDATING = "validating"
    READY = "ready_for_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FAILED = "failed"
    CANCELLED = "cancelled"

class EventKind(str, Enum):
    ROUTED = "routed"
    PLAN = "plan"
    TOOL_STARTED = "tool_started"
    TOOL_FINISHED = "tool_finished"
    MODEL_USAGE = "model_usage"
    GATE = "gate"
    REPAIR = "repair"
    STATUS = "status"
    ERROR = "error"
    ARTIFACT = "artifact"

_TRANSITIONS = {
    Status.QUEUED: {Status.ROUTING, Status.FAILED, Status.CANCELLED},
    Status.ROUTING: {Status.RUNNING, Status.FAILED, Status.CANCELLED},
    Status.RUNNING: {Status.VALIDATING, Status.FAILED, Status.CANCELLED},
    Status.VALIDATING: {Status.RUNNING, Status.READY, Status.FAILED, Status.CANCELLED},
    Status.READY: {Status.ACCEPTED, Status.REJECTED},
}

def can_transition(old: Status, new: Status) -> bool:
    return new in _TRANSITIONS.get(old, set())

@dataclass(frozen=True)
class Task:
    task_id: str
    title: str
    description: str
    project_id: str
    allowed_paths: tuple[str, ...]
    acceptance: tuple[str, ...]

@dataclass(frozen=True)
class RunContext:
    run_id: str
    task: Task
    base_commit_sha: str
    max_calls: int = 30
    timeout_s: int = 1200
    max_repairs: int = 2

@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]

@dataclass(frozen=True)
class ToolResult:
    ok: bool
    text: str
    data: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class Event:
    kind: EventKind
    message: str
    data: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""

@dataclass(frozen=True)
class GateReceipt:
    receipt_id: str
    candidate_sha256: str
    checks: tuple[Check, ...]
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)

@dataclass(frozen=True)
class AgentOutcome:
    succeeded: bool
    role: Role | None
    receipt_id: str | None = None
    report_path: str | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    error: str | None = None

class ToolPort(Protocol):
    def call(self, request: ToolCall) -> ToolResult: ...
    def cancelled(self) -> bool: ...

class EventSink(Protocol):
    def __call__(self, event: Event) -> None: ...

class GatePort(Protocol):
    def check(self) -> GateReceipt: ...

class AgentRunner(Protocol):
    def __call__(self, context: RunContext, tools: ToolPort,
                 emit: EventSink, gate: GatePort) -> AgentOutcome: ...


def ready_preconditions(outcome: AgentOutcome, receipt: GateReceipt,
                        actual_digest: str, *, commit_sha: str,
                        report_exists: bool, code_changed: bool,
                        cancelled: bool) -> bool:
    """Necessary checks; caller must also verify trusted receipt and artifacts."""
    return (outcome.succeeded and outcome.role is not None
            and bool(outcome.report_path) and outcome.receipt_id == receipt.receipt_id
            and bool(receipt.receipt_id) and receipt.passed
            and bool(actual_digest) and actual_digest == receipt.candidate_sha256
            and bool(commit_sha) and report_exists and code_changed and not cancelled)
