"""Opt-in real classification series. Expected test labels never enter model input."""
import argparse
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic

from contracts.types import RunContext, Task
from agent_core.agents.profiles import project_profile
from agent_core.agents.routing import classify, ROUTING_FUNCTION, ROUTING_FUNCTIONS
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget


ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "agent_core/spikes/routing_cases.json"


def source_digest():
    digest = sha256()
    for name in ("agent_core/agents/profiles.py", "agent_core/agents/routing.py",
                 "agent_core/agents/routing_probe.py", "agent_core/runtime/runner.py",
                 "agent_core/spikes/routing_cases.json", "agent_core/provider/gateway.py"):
        digest.update(name.encode())
        digest.update((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def run_series(gateway, cases, emit=print):
    budget = RunBudget(len(cases) * 2, 180)
    results, usage = [], []
    started = monotonic()
    for case in cases:
        diagnostics = []

        def record(event):
            if event.kind == "model_usage":
                usage.append(event.data)
            if "routing" in event.data:
                diagnostics.append(event.data["routing"])
            emit(json.dumps({"case_id": case["id"], **asdict(event)}, ensure_ascii=True))

        # Deliberately construct the public task only, excluding expected test labels.
        task = Task("routing-probe", "Routing classification", case["task"], case["project"], (), ())
        context = RunContext("routing-probe", task, "routing-only", max_calls=2, timeout_s=180, max_repairs=0)
        role, error = None, None
        before = budget.attempts
        try:
            profile = project_profile(task.project_id)
            decision = classify(context, profile, lambda messages: gateway.complete(
                messages, ROUTING_FUNCTIONS, role=None, budget=budget, emit=record,
                cancelled=lambda: False, function_name=ROUTING_FUNCTION), record)
            role = decision.role.value
        except AgentError as exc:
            error = str(exc)
            if diagnostics:
                role = next((d.get("selected_role") for d in reversed(diagnostics) if "selected_role" in d), None)
        observed = {"role": role, "error": error}
        passed = observed == case["expected"]
        row = {"event": "routing_case", "case_id": case["id"], "observed": observed,
               "expected": case["expected"], "passed": passed, "model_attempts": budget.attempts - before,
               "execution_profile_implemented": project_profile(case["project"]).implemented,
               "product_e2e": False}
        results.append(row)
        emit(json.dumps(row, ensure_ascii=True))
        if error in ("authentication_failed", "access_denied", "transport_or_tls_error", "timeout", "max_calls_exceeded",
                     "api_error", "provider_error", "invalid_model_request", "invalid_model_response"):
            break
    tokens = [u.get("total_tokens") for u in usage]
    summary = {"event": "routing_series", "product_e2e": False, "case_count": len(results),
               "planned_cases": len(cases), "passed": sum(r["passed"] for r in results),
               "ok": len(results) == len(cases) and all(r["passed"] for r in results),
               "model_attempts": budget.attempts, "elapsed_s": round(monotonic() - started, 3),
               "total_tokens": sum(tokens) if tokens and all(type(v) is int for v in tokens) else None,
               "source_sha256": source_digest()}
    emit(json.dumps(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-freemium", action="store_true", required=True)
    parser.add_argument("--ids", nargs="+")
    args = parser.parse_args()
    gateway = None
    try:
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        if args.ids:
            cases = [c for c in cases if c["id"] in args.ids]
            if not cases or len(cases) != len(set(args.ids)):
                raise AgentError("invalid_probe_case_ids")
        gateway = ModelGateway(replace(GatewaySettings.from_env(), max_retries=0, max_tokens=768))
        return 0 if run_series(gateway, cases)["ok"] else 1
    except AgentError as exc:
        print(json.dumps({"event": "routing_series_unavailable", "error": str(exc), "product_e2e": False}))
        return 1
    except Exception as exc:
        print(json.dumps({"event": "routing_series_unavailable", "error": "unexpected_probe_error",
                          "exception_type": type(exc).__name__, "product_e2e": False}))
        return 1
    finally:
        if gateway is not None:
            gateway.close()


if __name__ == "__main__":
    raise SystemExit(main())
