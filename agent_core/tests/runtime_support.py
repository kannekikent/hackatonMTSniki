"""Offline fixtures, kept outside production modules."""

from dataclasses import replace
from types import SimpleNamespace
from gigachat.models import Messages

from contracts.types import Check, GateReceipt, RunContext, Task, ToolResult
from agent_core.provider import GatewaySettings
from agent_core.runtime.runner import AgentRuntime


class CoreRuntime(AgentRuntime):
    """Isolate existing generic loop tests from the production Analyst policy.

    The real entry point always constructs the production runtime. Full staged
    Analyst integration is covered separately using the real ModelGateway.
    """
    def _workflow(self, context, reads):
        return None


SECRET = "offline-credential-secret"
PLAN = '{"role":"analyst","supported":true,"reason_category":"within_scope","steps":["Inspect files","Prepare candidate","Report"]}'


def settings(**changes):
    return replace(GatewaySettings(SECRET, "offline-base", retry_backoff_s=0), **changes)


def context(**changes):
    task = Task("task", "Synthetic task", "Prepare a small candidate", "ads-analytics",
                ("src/", "reports/"), ("Trusted checks pass",))
    return replace(RunContext("run", task, "base", max_calls=10, timeout_s=5, max_repairs=0), **changes)


def response(text="", name=None, args=None, *, with_usage=True, finish_reason="stop"):
    message = {"role": "assistant", "content": text}
    if name is not None:
        message["function_call"] = {"name": name, "arguments": args or {}}
    usage = SimpleNamespace(prompt_tokens=7, completion_tokens=3, total_tokens=10) if with_usage else None
    return SimpleNamespace(choices=[SimpleNamespace(
        message=Messages.model_validate(message), finish_reason=finish_reason)], usage=usage)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class Tools:
    def __init__(self):
        self.calls = []
        self.cancel = False
        self.result = ToolResult(True, "tool result", {"rows": 3})
        self.after_call = None

    def cancelled(self):
        return self.cancel

    def call(self, request):
        self.calls.append(request)
        if self.after_call:
            self.after_call()
        return self.result


class Gate:
    def __init__(self, receipts=None):
        self.calls = 0
        self.receipts = receipts or [GateReceipt("receipt", "a" * 64, (Check("checks", True),))]
        self.after_check = None

    def check(self):
        value = self.receipts[min(self.calls, len(self.receipts) - 1)]
        self.calls += 1
        if self.after_check:
            self.after_check()
        if isinstance(value, Exception):
            raise value
        return value
