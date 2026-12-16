"""Gemini Developer API generateContent transport for the existing ModelGateway."""

import json
from types import SimpleNamespace

import httpx

from agent_core.runtime.budget import AgentError
from agent_core.runtime.gemini_quota import GeminiQuota
from contracts.types import ToolCall


MAX_RESPONSE_BYTES = 512 * 1024
NATIVE_PART_FIELDS = {"text", "thought", "thoughtSignature", "functionCall"}


def model_call(parts):
    calls = [part["functionCall"] for part in parts if "functionCall" in part]
    if len(calls) > 1:
        raise AgentError("invalid_tool_arguments")
    if not calls:
        return None
    call = calls[0]
    if (not isinstance(call, dict) or not isinstance(call.get("name"), str) or not call["name"]
            or not isinstance(call.get("args", {}), dict)
            or ("id" in call and not isinstance(call["id"], str))):
        raise AgentError("invalid_tool_arguments")
    return call


def history_value(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def payload_from_runtime(payload):
    contents, system = [], []
    pending = None
    for item in payload["messages"]:
        role = item.get("role")
        text = item.get("content", "")
        if not isinstance(text, str):
            raise AgentError("invalid_model_request")
        if role == "user":
            value = history_value(text)
            if isinstance(value, dict) and value.get("runtime_context_reset") is True:
                contents.clear()
                pending = None
        if role == "function":
            if pending is None or item.get("name") != pending["name"]:
                raise AgentError("invalid_model_request")
            value = history_value(text)
            response = {"name": pending["name"], "response": value if isinstance(value, dict) else {"result": text}}
            if "id" in pending:
                response["id"] = pending["id"]
            contents.append({"role": "user", "parts": [{"functionResponse": response}]})
            pending = None
        elif pending is not None:
            raise AgentError("invalid_model_request")
        elif role == "system":
            system.append({"text": text})
        elif role == "assistant" and "gemini_content" in item:
            native = item["gemini_content"]
            pending = model_call(native["parts"])
            contents.append(native)
        elif role in ("assistant", "user"):
            contents.append({"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]})
        else:
            raise AgentError("invalid_model_request")
    if pending is not None or not contents:
        raise AgentError("invalid_model_request")

    result = {"contents": contents, "generationConfig": {"maxOutputTokens": payload["max_tokens"]}}
    if system:
        result["systemInstruction"] = {"parts": system}
    choice = payload.get("function_call", "none")
    if choice != "none":
        functions = payload["functions"]
        declarations = [{"name": item["name"], "description": item["description"],
                         "parametersJsonSchema": item["parameters"]} for item in functions]
        result["tools"] = [{"functionDeclarations": declarations}]
        config = {"mode": "AUTO"} if choice == "auto" else {"mode": "ANY", "allowedFunctionNames": [choice["name"]]}
        result["toolConfig"] = {"functionCallingConfig": config}
    return result


def token_usage(body):
    usage = body.get("usageMetadata") or {}
    candidates = usage.get("candidatesTokenCount")
    thoughts = usage.get("thoughtsTokenCount", 0)
    completion = candidates + thoughts if type(candidates) is int and type(thoughts) is int else None
    return SimpleNamespace(prompt_tokens=usage.get("promptTokenCount"), completion_tokens=completion,
                           total_tokens=usage.get("totalTokenCount"))


def decode(response, sanitize, max_output_chars):
    try:
        choices = response.body.get("candidates", [])
        if not choices and response.body.get("promptFeedback", {}).get("blockReason"):
            raise AgentError("model_refused_or_truncated")
        if len(choices) != 1:
            raise AgentError("invalid_model_response")
        choice = choices[0]
        finish = choice.get("finishReason")
        if finish == "MALFORMED_FUNCTION_CALL":
            raise AgentError("invalid_tool_arguments")
        if finish in ("MAX_TOKENS", "SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise AgentError("model_refused_or_truncated")
        if finish != "STOP":
            raise AgentError("invalid_model_response")
        native = choice["content"]
        parts = native["parts"]
        if (native.get("role") != "model" or not parts or any(
                not isinstance(part, dict) or not set(part) <= NATIVE_PART_FIELDS for part in parts)
                or sanitize(native) != native):
            raise AgentError("invalid_model_response")
        visible = [part for part in parts if part.get("thought") is not True]
        content = "".join(part.get("text", "") for part in visible)
        call = model_call(parts)
        if len(json.dumps([content, call], ensure_ascii=False)) > max_output_chars:
            raise AgentError("model_output_limit_exceeded")
        if call is not None and call["name"] not in response.allowed:
            raise AgentError("invalid_tool_arguments")
        if call is None and (response.forced or not content.strip()):
            raise AgentError("empty_model_response")
        message = {"role": "assistant", "content": content, "gemini_content": native}
        return message, ToolCall(call["name"], call.get("args", {})) if call else None
    except AgentError:
        raise
    except (TypeError, KeyError, ValueError, AttributeError):
        raise AgentError("invalid_model_response") from None


def daily_quota_error(response):
    try:
        details = response.json()["error"]["details"]
        return any("perday" in value.lower().replace("_", "") for detail in details
                   for violation in detail.get("violations", [])
                   for value in (violation.get("quotaId", ""), violation.get("quotaMetric", "")))
    except (TypeError, KeyError, ValueError, AttributeError):
        return False


class GeminiTransport:
    def __init__(self, settings):
        self.settings = settings
        self.quota = GeminiQuota()
        self.client = httpx.Client(base_url=settings.base_url, verify=True, follow_redirects=False,
                                  trust_env=False, headers={"x-goog-api-key": settings.credentials})

    def admit(self, payload, budget, cancelled):
        if budget.attempts >= budget.max_calls:
            raise AgentError("max_calls_exceeded")
        self.body = payload_from_runtime(payload)
        # Reserve a conservative input estimate. Settle to Google's input token count.
        estimate = len(json.dumps(self.body, ensure_ascii=False).encode("utf-8")) + 256
        self.reservation = self.quota.reserve(estimate, budget, cancelled)

    def request(self, payload, timeout_s, budget, cancelled):
        timeout = min(timeout_s, budget.check(cancelled))
        with self.client.stream("POST", f"/models/{self.settings.model}:generateContent",
                                json=self.body, timeout=timeout) as response:
            raw = bytearray()
            for chunk in response.iter_bytes():
                budget.check(cancelled)
                raw.extend(chunk)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise AgentError("model_output_limit_exceeded")
        # Status classification runs in ModelGateway, including bounded retries.
        received = httpx.Response(response.status_code, headers=response.headers, content=bytes(raw),
                                  request=response.request)
        try:
            received.raise_for_status()
        except httpx.HTTPStatusError as error:
            if received.status_code == 429 and daily_quota_error(received):
                self.quota.block_today()
                error.daily_quota_exhausted = True
            raise
        body = received.json()
        usage = token_usage(body)
        self.quota.settle(self.reservation, usage.prompt_tokens)
        choice = payload.get("function_call", "none")
        allowed = {item["name"] for item in payload.get("functions", [])} if choice != "none" else set()
        if isinstance(choice, dict):
            allowed = {choice["name"]}
        return SimpleNamespace(body=body, usage=usage, allowed=allowed, forced=isinstance(choice, dict))

    def close(self):
        self.client.close()
