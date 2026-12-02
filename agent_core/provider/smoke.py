"""Opt-in, one-attempt live smoke of the production ModelGateway."""

from dataclasses import asdict, replace
import json

from contracts.types import Role
from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget


def main():
    gateway = None
    try:
        # Every live attempt is explicit, including any retry.
        settings = replace(GatewaySettings.from_env(), max_retries=0)
        gateway = ModelGateway(settings)
        budget = RunBudget(1, 60)

        def emit(event):
            print(json.dumps(asdict(event), ensure_ascii=False), flush=True)

        reply = gateway.complete(
            [{"role": "user", "content": "Reply exactly A02_OK, without formatting or explanation."}],
            [], role=Role.ANALYST, budget=budget, emit=emit, cancelled=lambda: False,
        )
        ok = reply.call is None and reply.text.strip() == "A02_OK"
        print(json.dumps({"event": "gateway_smoke", "ok": ok, **budget.metrics()}), flush=True)
        return 0 if ok else 1
    except AgentError as error:
        print(json.dumps({"event": "gateway_smoke", "ok": False, "error": str(error)}), flush=True)
        return 1
    except Exception:
        print(json.dumps({"event": "gateway_smoke", "ok": False, "error": "smoke_failed"}), flush=True)
        return 1
    finally:
        if gateway is not None:
            try:
                gateway.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
