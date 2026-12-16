# Local experimental OpenRouter provider

Select with `AGENT_PROVIDER=openrouter`, `OPENROUTER_MODEL=<explicit :free ID>`
and `OPENROUTER_API_KEY` in the trusted agent subprocess. Keep credentials in
the operator's DPAPI store and restore them through stdin into trusted-worker
tmpfs; never use Docker Config.Env, images, Git, candidate mounts or frontend.
The operator must authorize gateway changes before enabling egress.

The default provider remains GigaChat. OpenRouter uses HTTPS with certificate
verification, no redirects, no environment proxy, zero-price provider limits,
no provider/model fallbacks and no implicit retries (default max_retries=0).
Other explicit free model IDs work without code changes if live catalog and
endpoints advertise zero token prices and tools/tool_choice support. The adapter
rejects paid IDs and metadata. Provider errors are bounded by the existing
runtime budget; every attempted operation emits the existing usage event.

Tool schemas retain name/description/parameters and omit GigaChat-specific
few-shot fields. Native assistant.tool_calls retain their IDs and JSON argument
strings. The next internal function result is serialized as role=tool with the
matching tool_call_id. GigaChat functions_state_id/function_call history is
rejected on this wire path. Multiple parallel calls are rejected because the
existing runtime dispatches one tool at a time. Trusted compaction removes old
pairs together and preserves the existing runtime prerequisites.

The operator records account quota before/after runs and also keeps a local
attempt count: provider quota counters may lag. Reserve enough of the daily
quota for the entire bounded run before creating a task. Initial protocol probes
have a separate cumulative five-request cap; runtime retries remain part of
max_calls. This experimental provider does not change task/grader acceptance.
