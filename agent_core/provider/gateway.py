"""Official SDK adapter with one in-flight model operation per worker process."""

from dataclasses import dataclass
import json
import os
import re
import threading

from gigachat import GigaChat
from gigachat.api.chat import chat_sync
from gigachat.exceptions import ResponseError
from gigachat.models import Chat
from httpx import HTTPError, TimeoutException, ConnectError, ReadError, RemoteProtocolError
from pydantic import ValidationError

from contracts.types import Event, EventKind, Role, ToolCall
from agent_core.runtime.budget import AgentError, RunBudget
from .settings import GatewaySettings


_MODEL_LOCK = threading.Lock()
_TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")


@dataclass(frozen=True)
class ModelReply:
    message: dict
    call: ToolCall | None = None

    @property
    def text(self) -> str:
        return self.message.get("content", "")


class ModelGateway:
    def __init__(self, settings: GatewaySettings):
        self.settings = settings
        self._client = None
        self._secrets = [settings.credentials]
        self._secrets.extend(value for name, value in os.environ.items()
                             if len(value) >= 8 and re.search(
                                 r"(?i)(TOKEN|PASSWORD|SECRET|CREDENTIALS|API_KEY)$", name))

    def clean(self, text: str) -> str:
        for secret in self._secrets:
            if secret:
                text = text.replace(secret, "[REDACTED]")
        return re.sub(
            r"(?i)(bearer\s+|basic\s+)[A-Za-z0-9_+/=.-]+",
            r"\1[REDACTED]", text,
        )

    def sanitize(self, value, depth=0):
        if depth > 32:
            raise AgentError("structured_data_limit_exceeded")
        if isinstance(value, str):
            return self.clean(value)
        if isinstance(value, dict):
            return {self.clean(key) if isinstance(key, str) else key:
                    self.sanitize(item, depth + 1) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.sanitize(item, depth + 1) for item in value]
        return value

    def _sdk_request(self, payload: dict, timeout_s: float, budget, cancelled):
        if self._client is None:
            self._client = GigaChat(
                credentials=self.settings.credentials, scope="GIGACHAT_API_PERS",
                base_url=self.settings.base_url,
                auth_url="https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
                verify_ssl_certs=True, ca_bundle_file=self.settings.ca_bundle_file,
                timeout=timeout_s, max_retries=0,
            )
        # Pinned SDK 0.2.4 exposes its HTTPX clients through these properties.
        # Update both timeouts as the run's remaining time decreases.
        self._client._client.timeout = timeout_s
        self._client._auth_client.timeout = timeout_s
        token = self._client.get_token()
        if token is None:
            raise AgentError("authentication_failed")
        if token.access_token not in self._secrets:
            self._secrets.append(token.access_token)
        self._client._client.timeout = min(self.settings.request_timeout_s, budget.check(cancelled))
        # SDK's decorated chat() retries a cached-token 401 internally. Calling
        # the SDK chat primitive keeps auth failures and attempts observable.
        return chat_sync(self._client._client, chat=Chat.model_validate(payload),
                         access_token=token.access_token)

    def complete(self, messages: list[dict], functions: list[dict], *,
                 role: Role | None, budget: RunBudget, emit, cancelled, function_name=None,
                 allow_functions=True) -> ModelReply:
        payload = {"model": self.settings.model_for(role), "messages": messages,
                   "temperature": 0, "max_tokens": self.settings.max_tokens}
        if functions:
            if not allow_functions and function_name is not None:
                raise AgentError("invalid_model_request")
            if function_name is not None and function_name not in {f["name"] for f in functions}:
                raise AgentError("invalid_model_request")
            choice = ({"name": function_name} if function_name else "auto") if allow_functions else "none"
            payload.update(functions=functions, function_call=choice)
        else:
            if function_name is not None:
                raise AgentError("invalid_model_request")
            payload["function_call"] = "none"
        try:
            payload = self.sanitize(payload)
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise AgentError("invalid_model_request") from None
        size = len(encoded.encode("utf-8"))
        categories = {name: sum(len(json.dumps(m, ensure_ascii=False).encode("utf-8"))
                                for m in messages if m.get("role") == name)
                      for name in ("system", "user", "assistant", "function")}
        categories["functions"] = len(json.dumps(functions, ensure_ascii=False).encode("utf-8"))
        if size > self.settings.max_context_bytes:
            try:
                emit(Event(EventKind.STATUS, "Model context limit reached", {"context_bytes": size,
                    "context_categories": categories}))
            except Exception:
                raise AgentError("event_sink_failed") from None
            raise AgentError("context_limit_exceeded")
        payload = json.loads(encoded)
        for retry in range(self.settings.max_retries + 1):
            while not _MODEL_LOCK.acquire(timeout=min(0.1, budget.check(cancelled))):
                pass
            response = None
            error = None
            http_status = None
            started = budget.clock()
            try:
                remaining = budget.reserve(cancelled)
            except Exception:
                _MODEL_LOCK.release()
                raise
            try:
                response = self._sdk_request(payload, min(remaining, self.settings.request_timeout_s),
                                             budget, cancelled)
            except ResponseError as exc:
                status = exc.status_code
                http_status = status if type(status) is int and 100 <= status <= 599 else None
                code = {401: "authentication_failed", 403: "access_denied",
                        429: "rate_limited"}.get(status, "api_error")
                error = AgentError(code)
                retryable = status == 429 or 500 <= status <= 599
            except (TimeoutException, TimeoutError):
                error = AgentError("timeout")
                retryable = False
            except (ValidationError, json.JSONDecodeError):
                error = AgentError("invalid_model_response")
                retryable = False
            except HTTPError as exc:
                category = ("connect" if isinstance(exc, ConnectError) else
                            "read" if isinstance(exc, ReadError) else
                            "protocol" if isinstance(exc, RemoteProtocolError) else "other")
                emit(Event(EventKind.STATUS, "Provider transport category", {"transport_category": category}))
                error = AgentError("transport_or_tls_error")
                retryable = False
            except AgentError as exc:
                error = exc
                retryable = False
            except Exception:
                error = AgentError("provider_error")
                retryable = False
            finally:
                _MODEL_LOCK.release()
            usage = getattr(response, "usage", None)
            tokens = {name: self._token_count(getattr(usage, name, None)) for name in _TOKEN_FIELDS}
            try:
                emit(Event(EventKind.MODEL_USAGE, "Model attempt completed", {
                    "attempt": budget.attempts, "model": self.clean(payload["model"]),
                    "ok": error is None, "error": str(error) if error else None,
                    "http_status": http_status,
                    "seconds": max(0.0, budget.clock() - started), **tokens,
                }))
            except Exception:
                raise AgentError("event_sink_failed") from None
            budget.check(cancelled)
            if error is None:
                return self._decode(response)
            if not retryable or retry == self.settings.max_retries:
                raise error from None
            if budget.attempts >= budget.max_calls:
                raise AgentError("max_calls_exceeded")
            budget.pause(self.settings.retry_backoff_s * (2 ** retry), cancelled)
        raise AgentError("provider_error")

    @staticmethod
    def _token_count(value):
        return value if type(value) is int and value >= 0 else None

    def _decode(self, response) -> ModelReply:
        try:
            choice = response.choices[0]
            if choice.finish_reason in ("blacklist", "length"):
                raise AgentError("model_refused_or_truncated")
            if choice.finish_reason not in ("stop", "function_call"):
                raise AgentError("invalid_model_response")
            message = choice.message.model_dump(mode="json", exclude_none=True)
            if message.get("role") != "assistant":
                raise AgentError("invalid_model_response")
            message = {key: value for key, value in message.items()
                       if key in ("role", "content", "function_call", "functions_state_id")}
            raw = json.dumps(self.sanitize(message), ensure_ascii=False, allow_nan=False)
            if len(raw) > self.settings.max_output_chars:
                raise AgentError("model_output_limit_exceeded")
            message = json.loads(raw)
            call = message.get("function_call")
            if call is not None:
                args = call["arguments"]
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (ValueError, TypeError):
                        raise AgentError("invalid_tool_arguments") from None
                if not isinstance(args, dict) or not isinstance(call["name"], str) or not call["name"]:
                    raise AgentError("invalid_tool_arguments")
                message["function_call"]["arguments"] = args
                return ModelReply(message, ToolCall(call["name"], args))
            if not isinstance(message.get("content"), str) or not message["content"].strip():
                raise AgentError("empty_model_response")
            return ModelReply(message)
        except AgentError:
            raise
        except Exception:
            raise AgentError("invalid_model_response") from None

    def close(self):
        if self._client is not None:
            self._client.close()
            self._client = None
