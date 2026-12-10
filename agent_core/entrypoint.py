"""Synchronous contracts-v1 entry point called by the trusted worker."""

from contracts.types import AgentOutcome, Event, EventKind, EventSink, GatePort, RunContext, ToolPort
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError
from agent_core.runtime.runner import AgentRuntime


def run_agent(context: RunContext, tools: ToolPort, emit: EventSink, gate: GatePort) -> AgentOutcome:
    gateway = None
    try:
        try:
            cancelled = tools.cancelled()
        except Exception:
            raise AgentError("cancellation_check_failed") from None
        if cancelled:
            raise AgentError("cancelled")
        gateway = ModelGateway(GatewaySettings.from_env())
        return AgentRuntime(gateway, prefetch_public_research=True).run(context, tools, emit, gate)
    except Exception as exc:
        code = str(exc) if isinstance(exc, AgentError) else "initialization_failed"
        try:
            emit(Event(EventKind.ERROR, code))
        except Exception:
            pass
        return AgentOutcome(False, None, error=code)
    finally:
        if gateway is not None:
            try:
                gateway.close()
            except Exception:
                pass
