# COORD-17 integration configuration

Production managed prefetch defaults to enabled. Set
`AGENT_PREFETCH_PUBLIC_RESEARCH=0` for a comparison run; `1` enables it.
Only these two values are accepted. The trusted worker forwards this setting
to Agent Core. Prefetch still uses ToolPort, ReadTracker, context limits and
the existing dataset sample budget.

Prepared OpenRouter configuration for a separately authorized ML E2E:

```text
AGENT_PROVIDER=openrouter
OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
OPENROUTER_TIMEOUT_SECONDS=120
OPENROUTER_MAX_RETRIES=0
OPENROUTER_MAX_TRANSPORT_RETRIES_TOTAL=2
OPENROUTER_MAX_TOKENS=4096
AGENT_MAX_CONTEXT_BYTES=65536
AGENT_MAX_TOOL_RESULT_BYTES=8192
AGENT_PREFETCH_PUBLIC_RESEARCH=1
```

Use the existing secure local key mechanism and trusted tmpfs; no key belongs
in source, Docker image/config, candidate or frontend. The adapter verifies
free pricing/tool support, requires TLS, disables redirects and paid fallback.
Every transport attempt consumes the shared model-call budget; the retry cap
is global to the ModelGateway instance, including compaction requests.

Target: `ads-ml` / `dev-ml-001`, baseline
`936e14b68f064cabd5aadf7b7d5f52abcc1c01a4`, max_calls=30,
max_repairs=5, timeout=1200s, fixture_mode=0. Before a live run, verify the
authorized account's current free quota and inference endpoint metadata;
allow at least 32 requests and account for all failures/retries locally.
COORD-17 performs no provider requests and starts no live E2E or benchmark.

GigaChat remains the default provider. Its SDK, tool protocol and TLS behavior
are preserved. C07 categories apply to the C05 dev ML gate; C06 FinalGate
keeps its calibrated generic feedback contract.
