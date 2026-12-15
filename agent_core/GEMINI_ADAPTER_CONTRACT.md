# Gemini adapter handoff for B (A11)

`AgentRuntime` continues to call `gateway.complete(messages, functions, *, role,
budget, emit, cancelled, function_name=None, allow_functions=True)` and expects
`ModelReply(message, call)`. The gateway owns API credentials, requests, response
decoding and provider errors. The runtime owns routing, tool validation and
dispatch, public verification, repair and the independent gate. Keep the
existing GigaChat gateway selectable.

## Required behavior

1. Map routing and implementation-plan turns to the exact requested function
   (`function_name`) or a validated structured JSON response. Return a single
   `ModelReply` with either nonempty text or one `ToolCall(name, args)`.
2. Map each advertised `functions` schema to Gemini declarations. Honor
   `allow_functions=False`; never expose a tool beyond the supplied list.
   The runtime validates arguments before any ToolPort dispatch. A malformed
   response must become `invalid_tool_arguments` or `invalid_model_response`,
   without executing the tool.
3. Preserve the model's original function-call part, call ID (when the selected
   API supplies one), and any opaque thought signature in `ModelReply.message`.
   The next request must pair that exact call with the adjacent trusted
   `role="function"` result. Do not synthesize a successful result for a
   preflight rejection; those are already delivered as user feedback.
4. Preserve native model history exactly while it remains in `messages`. The
   runtime's bounded compaction replaces old history with trusted public state
   and marks it `runtime_context_reset=true`. Treat this as a new provider
   conversation: discard any stored interaction ID or old signature chain.
   Never attach a compacted turn to an earlier provider conversation. The
   fresh request must carry the retained task, requirements, current source,
   plan, diagnostic and budget. No orphan function result is allowed.
5. Count every attempted Gemini request, including retries, against the
   existing `RunBudget` (`max_calls<=30`, `timeout_s<=1200`). Emit the existing
   `MODEL_USAGE` event with nullable prompt, completion and total tokens from
   the selected API's usage fields. Bound network time by remaining budget;
   classify authentication, quota/rate, timeout, transport/TLS and other API
   errors to existing safe codes. Never log raw response bodies or secrets.
6. Keep all three project profiles and `GatePort` unchanged. A model response
   is never evidence of source mutation, command success or gate success.

## API-specific checks B must perform

- **`generateContent`:** Re-send the original model content parts, including
  `thoughtSignature` on function-call parts when supplied, followed by the
  function response. A compaction reset starts a new independent request
  history. Verify the chosen model supports the required function selection.
- **Interactions API:** Pair `function_result.call_id` with the returned
  `function_call.id`. In stateless mode replay all returned thought and call
  steps unmodified. In stateful mode use `previous_interaction_id` only until
  `runtime_context_reset`; start a new interaction afterward.
- Check the selected model's actual response and usage shape with a small
  authorized probe before product use. No API key or inference is part of
  this A11 change.

Official references: [function calling](https://aistudio.google.com/docs/function-calling),
[structured output](https://aistudio.google.com/docs/structured-output),
[thinking and signatures](https://aistudio.google.com/docs/thinking#signatures),
[generateContent response and usage](https://aistudio.google.com/api-reference/generate-content).
