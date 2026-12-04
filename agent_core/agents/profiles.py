"""Role selection uses model reasoning and explicit project capabilities."""

from dataclasses import dataclass
from contracts.types import Role
from agent_core.runtime.budget import AgentError
from .analyst import INSTRUCTIONS


@dataclass(frozen=True)
class ProjectProfile:
    role: Role
    capabilities: str
    implemented: bool
    instructions: str = ""


PROFILES = {
    "ads-analytics": ProjectProfile(Role.ANALYST,
        "Investigate existing advertising data, missingness, CTR, campaign aggregates and analytical reports.",
        True, INSTRUCTIONS),
    "ads-etl": ProjectProfile(Role.ENGINEER,
        "Develop and repair ingestion, validation, deduplication and data transformation pipelines.", False),
    "ads-ml": ProjectProfile(Role.ML_ENGINEER,
        "Train and evaluate predictive models, features and temporally separated validation.", False),
}


def project_profile(project_id: str) -> ProjectProfile:
    if project_id not in PROFILES:
        raise AgentError("unsupported_project")
    return PROFILES[project_id]


def routing_instructions(profile: ProjectProfile) -> str:
    return (
        "Select a role using the requested deliverable, operations and project capabilities together. "
        "One keyword such as CTR or model is insufficient. Analyst investigates data and produces "
        "analytical findings. Engineer changes ETL pipelines. ML Engineer trains/evaluates models. "
        f"This project's capabilities: {profile.capabilities} "
        "Return role=null and supported=false for ambiguous, unrelated, unsupported or conflicting "
        "requests. Include a short reason based on the task and project, never expected_role or "
        "benchmark metadata. For supported requests return role, steps, supported=true and reason."
    )


def validate_route(profile: ProjectProfile, plan: dict) -> Role:
    if plan.get("role") is None:
        raise AgentError("ambiguous_task")
    try:
        role = Role(plan["role"])
    except (ValueError, TypeError, KeyError):
        raise AgentError("invalid_plan") from None
    if plan.get("supported", True) is not True or role != profile.role:
        raise AgentError("unsupported_task")
    return role
