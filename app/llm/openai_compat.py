"""Shared OpenAI-compatible client helper for Ollama and DeepSeek adapters."""

import time
from typing import Any

import openai
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError

from app.exceptions import ProviderError
from app.llm.interfaces import LLMRequest, LLMResponse, TokenUsageMetrics, execute_with_retry


def call_openai_compatible(
    *,
    client: OpenAI,
    provider_name: str,
    request: LLMRequest,
    max_retries: int,
    input_cost_per_1m: float | None,
    output_cost_per_1m: float | None,
    is_free_local: bool,
) -> LLMResponse:
    """Execute a chat completion via an OpenAI-compatible SDK client."""

    def _invoke() -> LLMResponse:
        start = time.monotonic()
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "timeout": float(request.timeout_seconds),
        }
        if request.json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            completion = client.chat.completions.create(**kwargs)
        except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
            raise ProviderError(
                f"Transient {provider_name} error: {exc}",
                provider=provider_name,
                retryable=True,
            ) from exc
        except APIStatusError as exc:
            retryable = exc.status_code >= 500 or exc.status_code == 429
            raise ProviderError(
                f"{provider_name} returned HTTP {exc.status_code}",
                provider=provider_name,
                retryable=retryable,
            ) from exc
        except openai.OpenAIError as exc:
            raise ProviderError(
                f"{provider_name} client error: {exc}",
                provider=provider_name,
                retryable=False,
            ) from exc

        elapsed_ms = int((time.monotonic() - start) * 1000)
        choice = completion.choices[0] if completion.choices else None
        content = (choice.message.content or "") if choice and choice.message else ""

        usage_obj = completion.usage
        in_tok = int(usage_obj.prompt_tokens or 0) if usage_obj else 0
        out_tok = int(usage_obj.completion_tokens or 0) if usage_obj else 0
        tot_tok = int(usage_obj.total_tokens or (in_tok + out_tok)) if usage_obj else 0

        if is_free_local:
            estimated_cost: float | None = 0.0
            cost_unknown = False
        elif input_cost_per_1m is not None and output_cost_per_1m is not None:
            estimated_cost = (in_tok / 1_000_000.0) * input_cost_per_1m + (
                out_tok / 1_000_000.0
            ) * output_cost_per_1m
            cost_unknown = False
        else:
            estimated_cost = None
            cost_unknown = True

        return LLMResponse(
            content=content,
            model=request.model,
            provider=provider_name,
            usage=TokenUsageMetrics(
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
            ),
            estimated_cost_usd=estimated_cost,
            cost_unknown=cost_unknown,
            latency_ms=elapsed_ms,
        )

    return execute_with_retry(_invoke, provider=provider_name, max_retries=max_retries)
