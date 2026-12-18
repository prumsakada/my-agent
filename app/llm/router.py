"""Provider selection, model routing, secret redaction, and safe response caching."""

import hashlib
import json

from app.config import Settings
from app.exceptions import ConfigurationError
from app.llm.deepseek import DeepSeekProvider
from app.llm.interfaces import (
    ChatMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    SchemaT,
    sanitize_text_for_llm,
)
from app.llm.mock import MockLLMProvider
from app.llm.ollama import OllamaProvider
from app.llm.usage_tracker import UsageTracker


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured LLM provider without silent paid fallback."""
    if settings.llm_provider == "ollama":
        return OllamaProvider(settings)
    if settings.llm_provider == "deepseek":
        return DeepSeekProvider(settings)
    if settings.llm_provider == "mock":
        return MockLLMProvider()
    raise ConfigurationError(f"Unsupported LLM provider: {settings.llm_provider}")


class LLMRouter:
    """Routes agent completions through configured providers, budgets, and sanitizers."""

    def __init__(
        self,
        settings: Settings,
        *,
        provider: LLMProvider | None = None,
        tracker: UsageTracker | None = None,
    ) -> None:
        self.settings = settings
        self.provider = provider or build_llm_provider(settings)
        self.tracker = tracker or UsageTracker.from_settings(settings)
        self._cache: dict[str, LLMResponse] = {}

    def _sanitize_messages(self, messages: list[ChatMessage]) -> list[ChatMessage]:
        return [
            ChatMessage(role=m.role, content=sanitize_text_for_llm(m.content))
            for m in messages
        ]

    @staticmethod
    def _cache_key(
        *,
        model: str,
        messages: list[ChatMessage],
        schema_name: str | None,
    ) -> str:
        payload = {
            "model": model,
            "schema": schema_name,
            "messages": [m.model_dump() for m in messages],
        }
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def complete(
        self,
        *,
        agent_name: str,
        messages: list[ChatMessage],
        max_tokens: int | None = None,
        temperature: float = 0.1,
        use_cache: bool = True,
    ) -> LLMResponse:
        """Send a sanitized chat completion request with budget enforcement."""
        sanitized = self._sanitize_messages(messages)
        model = self.settings.model_for_agent(agent_name)
        effective_max_tokens = min(
            max_tokens or self.settings.max_output_tokens,
            self.settings.max_output_tokens,
        )

        key = self._cache_key(model=model, messages=sanitized, schema_name=None)
        if use_cache and key in self._cache:
            cached = self._cache[key].model_copy(update={"cached": True})
            return cached

        self.tracker.assert_can_call(
            is_paid_provider=self.provider.is_paid,
            provider_name=self.provider.provider_name,
        )

        req = LLMRequest(
            messages=sanitized,
            model=model,
            max_tokens=effective_max_tokens,
            temperature=temperature,
            timeout_seconds=self.settings.llm_request_timeout_seconds,
        )
        response = self.provider.complete(req)
        self.tracker.record_response(agent_name=agent_name, response=response)
        if use_cache:
            self._cache[key] = response
        return response

    def complete_structured(
        self,
        *,
        agent_name: str,
        messages: list[ChatMessage],
        schema: type[SchemaT],
        max_tokens: int | None = None,
        temperature: float = 0.1,
        use_cache: bool = True,
    ) -> tuple[SchemaT, LLMResponse]:
        """Execute a structured JSON completion and validate against a Pydantic model."""
        sanitized = self._sanitize_messages(messages)
        model = self.settings.model_for_agent(agent_name)
        effective_max_tokens = min(
            max_tokens or self.settings.max_output_tokens,
            self.settings.max_output_tokens,
        )

        key = self._cache_key(
            model=model,
            messages=sanitized,
            schema_name=schema.__name__,
        )
        if use_cache and key in self._cache:
            cached = self._cache[key].model_copy(update={"cached": True})
            validated = schema.model_validate(cached.parsed_json or {})
            return validated, cached

        self.tracker.assert_can_call(
            is_paid_provider=self.provider.is_paid,
            provider_name=self.provider.provider_name,
        )

        req = LLMRequest(
            messages=sanitized,
            model=model,
            max_tokens=effective_max_tokens,
            temperature=temperature,
            timeout_seconds=self.settings.llm_request_timeout_seconds,
            json_mode=True,
        )
        validated, response = self.provider.complete_structured(req, schema)
        self.tracker.record_response(agent_name=agent_name, response=response)
        if use_cache:
            self._cache[key] = response
        return validated, response
