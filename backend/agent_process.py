"""Run the trusted agent with controller-owned tool and gate calls."""

from dataclasses import asdict
import json
import sys

from contracts.types import Check, GateReceipt, RunContext, Task, ToolResult


def message(payload):
    print(json.dumps(payload, ensure_ascii=False, allow_nan=False), flush=True)


def receive():
    line = sys.stdin.buffer.readline(65537)
    if not line.endswith(b"\n") or len(line) > 65536:
        raise RuntimeError("agent_pipe_closed")
    return json.loads(line)


def rpc(action, **payload):
    message({"action": action, **payload})
    return receive()


class ToolProxy:
    def call(self, request):
        result = rpc("tool", request=asdict(request))
        return ToolResult(**result)

    def cancelled(self):
        return rpc("cancelled")["cancelled"]


class GateProxy:
    def check(self):
        result = rpc("gate")
        result["checks"] = tuple(Check(**check) for check in result["checks"])
        return GateReceipt(**result)


def emit(event):
    rpc("emit", kind=event.kind, message=event.message, data=event.data)


if __name__ == "__main__":
    from agent_core.entrypoint import run_agent

    config = receive()
    task = config.pop("task")
    task["allowed_paths"] = tuple(task["allowed_paths"])
    task["acceptance"] = tuple(task["acceptance"])
    outcome = run_agent(RunContext(task=Task(**task), **config), ToolProxy(), emit, GateProxy())
    message({"action": "outcome", "result": asdict(outcome)})
