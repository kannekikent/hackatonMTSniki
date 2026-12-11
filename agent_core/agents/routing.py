"""One production router shared by the runtime and opt-in live classification probe."""
from dataclasses import dataclass
import json

from contracts.types import Event, EventKind, Role
from agent_core.runtime.budget import AgentError
from agent_core.spikes.gigachat_smoke import parse_json_object, SpikeError
from .profiles import ROUTING_SCHEMA, routing_instructions, validate_route, route_diagnostics, routing_refusal


CLASSIFICATION_LIMIT = 2
ROUTING_FUNCTION = "classify_task"
ROUTING_FUNCTIONS = [{"name": ROUTING_FUNCTION, "description":
    "Классификация задачи без исполнения. Для отсутствующей роли используй строку none. "
    "Для несовместимого проекта сохрани запрошенную роль и supported=false. Для неясной задачи none/false/ambiguous.",
    "parameters": {"type": "object", "properties": {
        "role": {"type": "string", "enum": ["analyst", "engineer", "ml_engineer", "none"]},
        "supported": {"type": "boolean"},
        "reason_category": {"type": "string", "enum": ["within_scope", "project_mismatch", "out_of_scope", "ambiguous"]},
        "steps": {"type": "array", "items": {"type": "string"}}},
        "required": ["role", "supported", "reason_category", "steps"]},
    "few_shot_examples": [
        {"request": "Составь инструкцию по ремонту велосипеда.", "params": {
            "role": "none", "supported": False, "reason_category": "out_of_scope", "steps": []}},
        {"request": "Разберись с этим.", "params": {
            "role": "none", "supported": False, "reason_category": "ambiguous", "steps": []}},
    ]}]
TERMINAL_REFUSALS = frozenset({"routing_project_incompatible", "routing_out_of_scope", "routing_ambiguous_task"})


@dataclass(frozen=True)
class RouteDecision:
    role: Role
    steps: list[str]
    message: dict
    messages: list[dict]


def classify(context, profile, complete, emit, *, read_only=False):
    prompt = routing_instructions(profile)
    prompt += (' Вызови classify_task. В её аргументах отсутствие роли передаётся строкой "none", '
               'которая однозначно соответствует внутреннему null; названия остальных ролей не меняются.')
    if read_only:
        prompt += " This run only diagnoses public source by reading files; plan no edits or execution."
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps({
        "title": context.task.title, "description": context.task.description,
        "project_id": context.task.project_id, "allowed_paths": context.task.allowed_paths,
        "acceptance": context.task.acceptance, "base_commit_sha": context.base_commit_sha,
        "limits": {"max_model_attempts": context.max_calls, "timeout_s": context.timeout_s,
                   "max_repairs": context.max_repairs}}, ensure_ascii=False)}]
    for attempt in range(1, CLASSIFICATION_LIMIT + 1):
        reply = complete(messages)
        parsed = None
        refusal = None
        if reply.call is not None:
            if reply.call.name == ROUTING_FUNCTION:
                parsed = dict(reply.call.args)
                if parsed.get("role") == "none":
                    parsed["role"] = None
            else:
                refusal = "routing_invalid_function"
        else:
            try:
                parsed = parse_json_object(reply.text, "routing_invalid_json")
            except SpikeError:
                refusal = "routing_invalid_json"
        # Determine a fixed refusal code without exposing any response body.
        if refusal is None:
            refusal = routing_refusal(profile, parsed)
        emit(Event(EventKind.STATUS, "Routing decision evaluated", {
            "routing": {**route_diagnostics(profile, parsed, refusal), "classification_attempt": attempt,
                        "classification_limit": CLASSIFICATION_LIMIT}}))
        if refusal is None:
            # The structured decision has been emitted before acceptance validation.
            role = validate_route(profile, parsed)
            # Internal routing is not a candidate tool call; do not leave an orphan
            # assistant function_call in the subsequent execution conversation.
            canonical = {"role": "assistant", "content": json.dumps(parsed, ensure_ascii=False)}
            return RouteDecision(role, parsed["steps"], canonical, messages)
        if refusal in TERMINAL_REFUSALS:
            raise AgentError(refusal)
        if attempt == CLASSIFICATION_LIMIT:
            emit(Event(EventKind.ERROR, "Routing classification limit reached", {
                "routing": {"classification_attempt": attempt, "classification_limit": CLASSIFICATION_LIMIT,
                            "refusal_category": refusal, "limit_reached": True}}))
            # Preserve model flags in diagnostics; never replace its requested role.
            raise AgentError("routing_project_incompatible" if refusal == "routing_role_project_mismatch" else refusal)
        # Correct a contradiction, not the semantic answer. Never replay untrusted raw output.
        diagnostic = route_diagnostics(profile, parsed, refusal)
        messages.append({"role": "user", "content":
            "Повторная классификация исходной задачи, последняя попытка. Ошибка ответа: " + refusal + ". "
            "Безопасные сведения об ошибке: " + json.dumps(diagnostic, ensure_ascii=False) + ". "
            "Если роль не соответствует возможностям текущего проекта, supported=true недопустимо: "
            "либо роль была выбрана неверно и её надо определить заново по задаче, либо реальная "
            "задача относится к другому проекту — тогда сохрани её роль, supported=false и "
            "reason_category=project_mismatch. Не превращай неподходящую задачу в подходящую. "
            'При routing_invalid_role используй только точные enum analyst/engineer/ml_engineer/null. '
            "Если задача не определяет конкретную работу, выбери ambiguous, не выдумывай задачу. "
            "Все поля schema обязательны. Ключи/Docker/реализация профиля не влияют на supported."})
    raise AgentError("routing_invalid_schema")
