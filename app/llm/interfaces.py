"""Provider-independent LLM interfaces, schemas, retries, and secret sanitization."""

import json
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field

from app.exceptions import ProviderError

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PRIVATE_KEY|CREDENTIAL)[A-Z0-9_]*)\s*=\s*([^\s'\"`]+|['\"][^'\"]+['\"])"
)
_SK_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b")
_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)


def sanitize_text_for_llm(text: str) -> str:
    """Redact potential credentials, API keys, and private keys before sending to an LLM."""
    cleaned = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    cleaned = _SECRET_ASSIGN_RE.sub(r"\1=[REDACTED]", cleaned)
    cleaned = _SK_TOKEN_RE.sub("[REDACTED_KEY]", cleaned)
    return cleaned


class ChatMessage(BaseModel):
    """Normalized chat message passed to an LLM provider."""

    role: Literal["system", "user", "assistant"]
    content: str


class TokenUsageMetrics(BaseModel):
    """Token counts returned or estimated for a single LLM call."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class LLMRequest(BaseModel):
    """Provider-independent chat completion request."""

    messages: list[ChatMessage] = Field(min_length=1)
    model: str = Field(min_length=1)
    max_tokens: int = Field(default=2000, ge=1, le=32000)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    timeout_seconds: int = Field(default=90, ge=1, le=600)
    json_mode: bool = False


class LLMResponse(BaseModel):
    """Normalized response from any LLM provider."""

    content: str
    model: str
    provider: str
    usage: TokenUsageMetrics
    parsed_json: dict[str, Any] | None = None
    estimated_cost_usd: float | None = None
    cost_unknown: bool = False
    latency_ms: int = 0
    cached: bool = False


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from plain JSON or markdown-fenced JSON output."""
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()

    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidate = stripped[start : end + 1]
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Model output did not contain a valid JSON object.")


def execute_with_retry(
    fn: Callable[[], LLMResponse],
    *,
    provider: str,
    max_retries: int = 2,
    backoff_seconds: float = 0.5,
) -> LLMResponse:
    """Retry transient provider errors with exponential backoff."""
    attempt = 0
    while True:
        try:
            return fn()
        except ProviderError as exc:
            if not exc.retryable or attempt >= max_retries:
                raise
            time.sleep(backoff_seconds * (2**attempt))
            attempt += 1


class LLMProvider(ABC):
    """Abstract base interface for all LLM provider adapters."""

    provider_name: str
    is_paid: bool

    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Execute a normalized chat completion request."""

    def complete_structured(
        self,
        request: LLMRequest,
        schema: type[SchemaT],
    ) -> tuple[SchemaT, LLMResponse]:
        """Execute completion requesting JSON output and validate against a Pydantic schema."""
        json_request = request.model_copy(update={"json_mode": True})
        response = self.complete(json_request)
        try:
            data = response.parsed_json or extract_json_object(response.content)
            validated = schema.model_validate(data)
        except Exception as exc:
            raise ProviderError(
                f"Structured output validation failed for {schema.__name__}: {exc}",
                provider=self.provider_name,
                retryable=False,
            ) from exc
        response.parsed_json = data
        return validated, response
