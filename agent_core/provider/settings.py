"""Explicit role-to-model configuration for the trusted worker."""

from dataclasses import dataclass, field
import math
import os
from urllib.parse import urlsplit

from contracts.types import Role
from agent_core.runtime.budget import AgentError

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite")


@dataclass(frozen=True)
class GatewaySettings:
    credentials: str = field(repr=False)
    model: str
    role_models: dict[Role, str] = field(default_factory=dict)
    ca_bundle_file: str | None = None
    request_timeout_s: float = 30.0
    max_retries: int = 2
    retry_backoff_s: float = 0.5
    max_context_bytes: int = 65536
    max_output_chars: int = 16384
    max_tool_result_bytes: int = 8192
    max_tokens: int = 4096
    base_url: str = "https://gigachat.devices.sberbank.ru/api/v1"
    provider: str = "gigachat"
    max_transport_retries_total: int = 0

    def __post_init__(self):
        if self.provider not in ("gigachat", "openrouter", "gemini"):
            raise AgentError("invalid_provider_configuration")
        if self.provider == "gemini" and (self.base_url != GEMINI_URL or self.model not in GEMINI_MODELS
                                          or self.role_models):
            raise AgentError("invalid_provider_configuration")
        if self.provider == "openrouter" and (
                self.base_url.rstrip('/') != "https://openrouter.ai/api/v1"
                or any(not isinstance(m, str) or not m.endswith(":free")
                       for m in (self.model, *self.role_models.values()))):
            raise AgentError("invalid_provider_configuration")
        endpoint = urlsplit(self.base_url) if isinstance(self.base_url, str) else None
        if (endpoint is None or endpoint.scheme != "https" or not endpoint.hostname
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
            raise AgentError("invalid_provider_configuration")
        if (not isinstance(self.credentials, str) or not self.credentials
                or not isinstance(self.model, str) or not self.model.strip()):
            raise AgentError("missing_provider_configuration")
        for value in (self.request_timeout_s, self.retry_backoff_s):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise AgentError("invalid_provider_configuration")
        if self.request_timeout_s == 0:
            raise AgentError("invalid_provider_configuration")
        if type(self.max_retries) is not int or not 0 <= self.max_retries <= 3:
            raise AgentError("invalid_provider_configuration")
        if (type(self.max_transport_retries_total) is not int
                or not 0 <= self.max_transport_retries_total <= 2):
            raise AgentError("invalid_provider_configuration")
        for value in (self.max_context_bytes, self.max_output_chars,
                      self.max_tool_result_bytes, self.max_tokens):
            if type(value) is not int or value <= 0:
                raise AgentError("invalid_provider_configuration")
        if any(not isinstance(role, Role) or not isinstance(model, str) or not model.strip()
               for role, model in self.role_models.items()):
            raise AgentError("invalid_provider_configuration")

    @classmethod
    def from_env(cls):
        try:
            if os.environ.get("AGENT_PROVIDER") == "gemini":
                return cls(
                    credentials=os.environ.get("GEMINI_API_KEY", ""),
                    model=os.environ.get("GEMINI_MODEL", ""), provider="gemini", base_url=GEMINI_URL,
                    request_timeout_s=60, max_retries=2, retry_backoff_s=1,
                    max_context_bytes=int(os.environ.get("AGENT_MAX_CONTEXT_BYTES", "65536")),
                    max_tool_result_bytes=int(os.environ.get("AGENT_MAX_TOOL_RESULT_BYTES", "8192")),
                )
            if os.environ.get("AGENT_PROVIDER", "gigachat") == "openrouter":
                return cls(
                    credentials=os.environ.get("OPENROUTER_API_KEY", ""),
                    model=os.environ.get("OPENROUTER_MODEL", ""),
                    provider="openrouter", base_url="https://openrouter.ai/api/v1",
                    request_timeout_s=float(os.environ.get("OPENROUTER_TIMEOUT_SECONDS", "60")),
                    max_retries=int(os.environ.get("OPENROUTER_MAX_RETRIES", "0")),
                    max_transport_retries_total=int(os.environ.get("OPENROUTER_MAX_TRANSPORT_RETRIES_TOTAL", "0")),
                    max_context_bytes=int(os.environ.get("AGENT_MAX_CONTEXT_BYTES", "65536")),
                    max_tool_result_bytes=int(os.environ.get("AGENT_MAX_TOOL_RESULT_BYTES", "8192")),
                    max_tokens=int(os.environ.get("OPENROUTER_MAX_TOKENS", "4096")),
                )
            if os.environ.get("AGENT_PROVIDER", "gigachat") != "gigachat":
                raise AgentError("invalid_provider_configuration")
            return cls(
                credentials=os.environ.get("GIGACHAT_CREDENTIALS", ""),
                model=os.environ.get("GIGACHAT_MODEL") or os.environ.get("GIGACHAT_MODEL_ANALYST", ""),
                role_models={role: os.environ[f"GIGACHAT_MODEL_{suffix}"]
                             for role, suffix in ((Role.ANALYST, "ANALYST"),
                                                  (Role.ENGINEER, "ENGINEER"),
                                                  (Role.ML_ENGINEER, "ML"))
                             if os.environ.get(f"GIGACHAT_MODEL_{suffix}")},
                ca_bundle_file=os.environ.get("GIGACHAT_CA_BUNDLE_FILE") or None,
                request_timeout_s=float(os.environ.get("GIGACHAT_TIMEOUT_SECONDS", "30")),
                max_retries=int(os.environ.get("GIGACHAT_MAX_RETRIES", "2")),
                max_context_bytes=int(os.environ.get("AGENT_MAX_CONTEXT_BYTES", "65536")),
                max_tool_result_bytes=int(os.environ.get("AGENT_MAX_TOOL_RESULT_BYTES", "8192")),
                max_tokens=int(os.environ.get("GIGACHAT_MAX_TOKENS", "4096")),
                base_url=os.environ.get("GIGACHAT_BASE_URL") or "https://gigachat.devices.sberbank.ru/api/v1",
            )
        except (TypeError, ValueError):
            raise AgentError("invalid_provider_configuration") from None

    def model_for(self, role: Role | None) -> str:
        return self.role_models.get(role, self.model)
