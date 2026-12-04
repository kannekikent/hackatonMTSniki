"""Opt-in live protocol evidence. Read-only fixtures, never product E2E."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from time import monotonic

from contracts.types import EventKind, Role, RunContext, Task, ToolResult
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.runner import AgentRuntime
from agent_core.runtime.budget import AgentError


REQUIRED_READS = frozenset(("README.md", "src/analyze.py"))


class PublicProbeTools:
    def __init__(self):
        root = Path(__file__).resolve().parents[3] / "data_platform/projects/ads-analytics/template"
        self.files = {name: (root / name).read_text(encoding="utf-8") for name in REQUIRED_READS}
        self.successful_reads = set()

    def cancelled(self):
        return False

    def call(self, request):
        if request.name == "list_files" and request.args["path"] == ".":
            return ToolResult(True, "\n".join(sorted(self.files)))
        if request.name == "search_docs":
            return ToolResult(True, self.files["README.md"])
        if request.name == "read_file" and request.args["path"] in self.files:
            path = request.args["path"]
            self.successful_reads.add(path)
            return ToolResult(True, self.files[path], {"path": path, "truncated": False})
        return ToolResult(False, "Read-only probe: requested operation is unavailable.")


class ProtocolGateway(ModelGateway):
    """Record only paths whose successful full results reached a successful model call."""
    def __init__(self, settings):
        super().__init__(settings)
        self.consumed_reads = set()

    def complete(self, messages, functions, **kwargs):
        reply = super().complete(messages, functions, **kwargs)
        for previous, message in zip(messages, messages[1:]):
            call = previous.get("function_call", {})
            if (previous.get("role") != "assistant" or call.get("name") != "read_file"
                    or message.get("role") != "function" or message.get("name") != "read_file"):
                continue
            result = json.loads(message["content"])
            path = call.get("arguments", {}).get("path")
            if (path in REQUIRED_READS and result.get("ok") is True
                    and result.get("text") and not result.get("truncated")
                    and result.get("data", {}).get("truncated") is False
                    and result["data"].get("path") == path):
                self.consumed_reads.add(path)
        return reply


class UnusedProbeGate:
    def check(self):
        raise RuntimeError("Read-only diagnostics must never request validation")


def run_probe(gateway, *, tools=None, emit=None):
    tools = tools or PublicProbeTools()
    events = []

    def record(event):
        events.append(event)
        if emit:
            emit(event)

    task = Task("a03-probe", "Review analytics source",
                "Read README.md and src/analyze.py through read_file and explain missing analysis. "
                "Read-only diagnostic, no edits or execution.", "ads-analytics", (),
                ("Inspect both public files and summarize the observed contents",))
    started = monotonic()
    outcome = AgentRuntime(gateway, read_only=True).run(
        RunContext("a03-probe", task, "probe-baseline", max_calls=8, timeout_s=120, max_repairs=0),
        tools, record, UnusedProbeGate())
    routed = any(e.kind == EventKind.ROUTED and e.data.get("role") == Role.ANALYST.value for e in events)
    planned = any(e.kind == EventKind.PLAN and e.data.get("steps") for e in events)
    continued = REQUIRED_READS <= gateway.consumed_reads
    completed = outcome.error == "diagnostic_complete" and not outcome.succeeded
    protocol_ok = routed and planned and REQUIRED_READS <= tools.successful_reads and continued and completed
    usage = [e.data for e in events if e.kind == EventKind.MODEL_USAGE]
    tokens = [u.get("total_tokens") for u in usage]
    return {"event": "a03_protocol_probe", "test_mode": True, "product_e2e": False,
            "protocol_ok": bool(protocol_ok), "role": outcome.role.value if outcome.role else None,
            "plan_observed": planned, "successful_reads": sorted(tools.successful_reads),
            "results_delivered": sorted(gateway.consumed_reads), "continuation_observed": continued,
            "diagnostic_completed": completed, "outcome_succeeded": outcome.succeeded,
            "error": None if protocol_ok else outcome.error or "protocol_incomplete",
            "model_attempts": len(usage),
            "total_tokens": sum(tokens) if tokens and all(type(t) is int for t in tokens) else None,
            "elapsed_s": round(monotonic() - started, 3)}


def main():
    gateway = None
    try:
        gateway = ProtocolGateway(replace(GatewaySettings.from_env(), max_retries=0))
        result = run_probe(gateway, emit=lambda event: print(
            json.dumps(asdict(event), ensure_ascii=False), flush=True))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0 if result["protocol_ok"] else 1
    except AgentError as error:
        print(json.dumps({"event": "a03_protocol_probe", "protocol_ok": False, "error": str(error)}))
        return 1
    except Exception as error:
        print(json.dumps({"event": "a03_protocol_probe", "protocol_ok": False,
                          "error": "probe_unavailable", "exception_type": type(error).__name__}))
        return 1
    finally:
        if gateway is not None:
            gateway.close()


if __name__ == "__main__":
    raise SystemExit(main())
