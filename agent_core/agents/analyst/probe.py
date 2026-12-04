"""Live protocol probe with read-only public fixtures, never product E2E."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from time import monotonic
from contracts.types import Check, EventKind, GateReceipt, RunContext, Task, ToolResult
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.runner import AgentRuntime
from agent_core.runtime.budget import AgentError


class PublicProbeTools:
    def __init__(self):
        root = Path(__file__).resolve().parents[3] / "data_platform/projects/ads-analytics/template"
        self.files = {name: (root / name).read_text(encoding="utf-8")
                      for name in ("README.md", "src/analyze.py")}

    def cancelled(self):
        return False

    def call(self, request):
        if request.name == "list_files":
            return ToolResult(True, "\n".join(self.files))
        if request.name == "search_docs":
            return ToolResult(True, self.files["README.md"])
        if request.name == "read_file" and request.args["path"] in self.files:
            return ToolResult(True, self.files[request.args["path"]])
        return ToolResult(False, "Read-only protocol probe. Requested operation is unavailable.")


class RefusingProbeGate:
    def check(self):
        return GateReceipt("probe-only", "0" * 64, (Check("execution", False),))


def main():
    gateway = None
    try:
        gateway = ModelGateway(replace(GatewaySettings.from_env(), max_retries=0))
        task = Task("a03-probe", "Review analytics source",
                    "Read README.md and src/analyze.py through tools and explain missing CTR analysis. "
                    "This is a read-only diagnostic run. Finish with a report of what you inspected.",
                    "ads-analytics", ("src/", "reports/"), ("Inspect public docs and code",))
        events = []

        def emit(event):
            events.append(event)
            print(json.dumps(asdict(event), ensure_ascii=False), flush=True)

        started = monotonic()
        outcome = AgentRuntime(gateway).run(
            RunContext("a03-probe", task, "probe-baseline", max_calls=8, timeout_s=120, max_repairs=0),
            PublicProbeTools(), emit, RefusingProbeGate())
        kinds = [e.kind for e in events]
        continued = any(e.kind == EventKind.MODEL_USAGE and EventKind.TOOL_FINISHED in kinds[:i]
                        for i, e in enumerate(events))
        protocol_ok = all(k in kinds for k in (EventKind.ROUTED, EventKind.PLAN, EventKind.TOOL_FINISHED)) and continued
        usage = [e.data for e in events if e.kind == EventKind.MODEL_USAGE]
        tokens = [u.get("total_tokens") for u in usage]
        print(json.dumps({"event": "a03_protocol_probe", "test_mode": True, "product_e2e": False,
                          "protocol_ok": protocol_ok, "continuation_observed": continued,
                          "outcome_succeeded": outcome.succeeded, "error": outcome.error,
                          "model_attempts": len(usage),
                          "total_tokens": sum(tokens) if tokens and all(type(t) is int for t in tokens) else None,
                          "elapsed_s": monotonic() - started}), flush=True)
        return 0 if protocol_ok and not outcome.succeeded else 1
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
