"""Bounded A01 experiment using a single deterministic function."""

import json
from time import perf_counter


FUNCTION = {
    "name": "count_missing",
    "description": "Count -1 missing-value sentinels in a short synthetic column.",
    "parameters": {
        "type": "object",
        "properties": {"values": {"type": "array", "items": {"type": "integer"}}},
        "required": ["values"],
    },
    "return_parameters": {
        "type": "object",
        "properties": {"missing": {"type": "integer"}},
        "required": ["missing"],
    },
}
# Use -1 as the missing sentinel so every input fits the API's integer schema.


class SpikeError(Exception):
    """A diagnostic with a fixed, safe message."""


def run(task, chat, emit, *, max_calls=3, require_tool=False):
    messages = [{"role": "user", "content": task}]
    completed_tool = False
    for index in range(max_calls):
        started = perf_counter()
        try:
            response = chat({
                "messages": list(messages),
                "functions": [FUNCTION],
                "function_call": (
                    {"name": FUNCTION["name"]}
                    if require_tool and not completed_tool else "auto"
                ),
                "temperature": 0,
            })
        except SpikeError:
            emit({"event": "model_error", "call": index + 1,
                  "seconds": round(perf_counter() - started, 3)})
            raise
        emit({"event": "model_response", "call": index + 1,
              "seconds": round(perf_counter() - started, 3)})
        message = response.choices[0].message
        call = message.function_call
        if call is None:
            if not message.content or (require_tool and not completed_tool):
                raise SpikeError("missing_expected_response")
            return message.content

        if call.name != FUNCTION["name"]:
            raise SpikeError("unknown_tool")
        args = call.arguments
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                raise SpikeError("invalid_tool_arguments") from None
        if not isinstance(args, dict) or args.keys() != {"values"}:
            raise SpikeError("invalid_tool_arguments")
        values = args["values"]
        if (not isinstance(values, list) or len(values) > 100
                or any(type(value) is not int for value in values)):
            raise SpikeError("invalid_tool_arguments")
        if index + 1 == max_calls:
            break
        result = {"missing": values.count(-1)}
        messages.extend([
            message.model_dump(mode="json", exclude_none=True),
            {"role": "function", "name": FUNCTION["name"],
             "content": json.dumps(result)},
        ])
        completed_tool = True
        emit({"event": "tool_completed"})
    raise SpikeError("iteration_limit")
