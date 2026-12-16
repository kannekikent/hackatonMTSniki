"""Use a single explicit network path for every Gemini request."""

import os

import httpx

from agent_core.runtime.budget import AgentError


PROXY = "http://sota-vpn:8080"


def uses_sota():
    mode = os.environ.get("GEMINI_EGRESS_MODE", "direct")
    if mode not in {"direct", "sota"}:
        raise AgentError("invalid_provider_configuration")
    return mode == "sota"


def gemini_client(base_url, credentials, *, timeout=10):
    return httpx.Client(base_url=base_url, verify=True, follow_redirects=False, trust_env=False,
                        proxy=PROXY if uses_sota() else None, timeout=timeout,
                        headers={"x-goog-api-key": credentials})


def wait_for_sota(budget, cancelled):
    if not uses_sota():
        return
    with httpx.Client(trust_env=False, follow_redirects=False) as local:
        for delay in (0, 1, 2, 4, 8, 8):
            if delay:
                budget.pause(delay, cancelled)
            try:
                response = local.get(PROXY + "/ready", timeout=min(2, budget.check(cancelled)))
            except httpx.TransportError:
                continue
            if response.status_code == 200:
                return
    raise AgentError("transport_or_tls_error")
