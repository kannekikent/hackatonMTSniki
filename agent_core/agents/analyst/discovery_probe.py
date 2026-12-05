"""Real production discovery protocol; immutable public files, no execution/gate."""
import argparse
from codecs import utf_8_decode
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic

from contracts.types import Role, RunContext, Task, ToolCall, ToolResult
from agent_core.agents.analyst.workflow import AnalystWorkflow, REQUIRED
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError
from agent_core.runtime.reading import ReadTracker
from agent_core.runtime.runner import AgentRuntime


ROOT = Path(__file__).resolve().parents[3]
PUBLIC = {name: ROOT / "data_platform/projects/ads-analytics/template" / name
          for name in ("README.md", "src/analyze.py", "tests/test_analysis.py")}
PUBLIC.update({"schemas/advertising.json": ROOT / "data_platform/schemas/advertising.json",
               "data/smoke.json": ROOT / "data_platform/fixtures/smoke.json"})


def source_digest():
    h = sha256()
    for name in ("agent_core/agents/analyst/discovery_probe.py", "agent_core/runtime/runner.py",
                 "agent_core/runtime/recovery.py", "agent_core/runtime/reading.py", "agent_core/runtime/tools.py",
                 "agent_core/provider/gateway.py", "agent_core/agents/analyst/workflow.py",
                 "agent_core/agents/profiles.py", "agent_core/agents/routing.py"):
        h.update(name.encode())
        h.update((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


class PublicDiscoveryTools:
    def __init__(self):
        self.files = {name: path.read_bytes() for name, path in PUBLIC.items()}
        self.reads = ReadTracker()
        self.calls = []
        self.listed_src = False

    def cancelled(self):
        return False

    def call(self, request):
        self.calls.append(request)
        if request.name == "list_files":
            path = request.args["path"]
            hits = [p for p in sorted(self.files) if path == "." or p == path or p.startswith(path + "/")]
            if path == "src":
                self.listed_src = True
            return ToolResult(True, "\n".join(hits))
        if request.name == "search_docs":
            return ToolResult(True, self.files["README.md"].decode("utf-8"))
        if request.name == "read_file" and request.args["path"] in self.files:
            raw = self.files[request.args["path"]]
            offset, limit = request.args.get("offset", 0), request.args.get("limit", 7000)
            if not 0 <= offset <= len(raw) or not 1 <= limit <= 7000:
                return ToolResult(False, "invalid_read_arguments")
            try:
                text, consumed = utf_8_decode(raw[offset:offset + limit], "strict", offset + limit >= len(raw))
            except UnicodeError:
                return ToolResult(False, "invalid_utf8_boundary: use the previous next_offset")
            if raw[offset:] and not consumed:
                return ToolResult(False, "limit_splits_character: increase the page size")
            end = offset + consumed
            result = ToolResult(True, text, {"offset": offset, "next_offset": end if end < len(raw) else None,
                                             "total_bytes": len(raw), "truncated": end < len(raw)})
            self.reads.observe(request, result)
            return result
        return ToolResult(False, "read_only_public_fixture: requested operation unavailable")


class DiscoveryRuntime(AgentRuntime):
    def _workflow(self, context, reads):
        return AnalystWorkflow(reads)


class DeliveryGateway(ModelGateway):
    def __init__(self, settings):
        super().__init__(settings)
        self.delivered = ReadTracker()
        self.seen = set()

    def complete(self, messages, functions, **kwargs):
        reply = super().complete(messages, functions, **kwargs)
        for index, (previous, current) in enumerate(zip(messages, messages[1:])):
            call = previous.get("function_call", {})
            if (index in self.seen or previous.get("role") != "assistant" or call.get("name") != "read_file"
                    or current.get("role") != "function" or current.get("name") != "read_file"):
                continue
            value = json.loads(current["content"])
            args = call.get("arguments", {})
            # Use metadata from the actual capped port result, not the model's requested limit.
            args = {**args, "limit": 7000}
            result = ToolResult(value.get("ok") is True, value.get("text", ""), value.get("data", {}))
            if result.data.get("pagination_source") == "runtime_prerequisite" and "offset" not in args:
                args["offset"] = result.data.get("offset")
            self.delivered.observe(ToolCall("read_file", args), result, clipped=bool(value.get("truncated")))
            self.seen.add(index)
        return reply


class ForbiddenGate:
    def check(self):
        raise RuntimeError("A diagnostic must not request a candidate receipt")


def run_probe(gateway, *, tools=None, emit=print):
    tools = tools or PublicDiscoveryTools()
    events = []
    def record(event):
        events.append(event)
        emit(json.dumps(asdict(event), ensure_ascii=True))
    task = Task("discovery-probe", "Public analytics discovery",
                "Исследуй публичный рекламный проект и составь план доработки анализа показов, "
                "уникальных кликов за 24 часа, CTR и пропусков по кампаниям. Это read-only "
                "диагностика: изучи все обязательные файлы и структуру входа, без правок и запуска кода.",
                "ads-analytics", (), ())
    started = monotonic()
    outcome = DiscoveryRuntime(gateway, read_only=True).run(
        RunContext("discovery-probe", task, "public-fixture", max_calls=16, timeout_s=180, max_repairs=2),
        tools, record, ForbiddenGate())
    read = [p for p in REQUIRED if tools.reads.complete(p)]
    delivered = [p for p in REQUIRED if gateway.delivered.complete(p)]
    data_sample = "data/smoke.json" in gateway.delivered.sampled
    plan = any(e.kind == "plan" and e.data.get("phase") == "implementation" for e in events)
    usage = [e.data for e in events if e.kind == "model_usage"]
    tokens = [u.get("total_tokens") for u in usage]
    complete = outcome.error == "diagnostic_complete" and not outcome.succeeded
    ok = (complete and outcome.role == Role.ANALYST and tools.listed_src and set(read) == set(REQUIRED)
          and set(delivered) == set(REQUIRED) and data_sample and plan
          and all(c.name in ("read_file", "list_files", "search_docs") for c in tools.calls))
    summary = {"event": "a03_discovery_protocol", "test_mode": True, "product_e2e": False,
               "protocol_ok": bool(ok), "listed_src": tools.listed_src, "full_reads": read,
               "full_results_delivered": delivered, "bounded_input_delivered": data_sample,
               "sample_bytes": tools.reads.sample_bytes, "implementation_plan_observed": plan,
               "diagnostic_complete": complete, "outcome_succeeded": outcome.succeeded,
               "error": None if ok else outcome.error, "model_attempts": len(usage),
               "corrections": outcome.metrics.get("corrections", 0),
               "total_tokens": sum(tokens) if tokens and all(type(t) is int for t in tokens) else None,
               "elapsed_s": round(monotonic() - started, 3), "source_sha256": source_digest()}
    emit(json.dumps(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-freemium", action="store_true", required=True)
    parser.parse_args()
    gateway = None
    try:
        gateway = DeliveryGateway(replace(GatewaySettings.from_env(), max_retries=0))
        return 0 if run_probe(gateway)["protocol_ok"] else 1
    except AgentError as error:
        print(json.dumps({"event": "a03_discovery_unavailable", "error": str(error), "product_e2e": False}))
        return 1
    except Exception as error:
        print(json.dumps({"event": "a03_discovery_unavailable", "error": "probe_error",
                          "exception_type": type(error).__name__, "product_e2e": False}))
        return 1
    finally:
        if gateway is not None:
            gateway.close()


if __name__ == "__main__":
    raise SystemExit(main())
