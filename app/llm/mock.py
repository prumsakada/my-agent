"""Deterministic mock LLM provider for offline tests and evaluation."""

from collections.abc import Callable

from app.llm.interfaces import LLMProvider, LLMRequest, LLMResponse, TokenUsageMetrics


class MockLLMProvider(LLMProvider):
    """In-memory deterministic LLM provider with optional custom responder."""

    provider_name = "mock"
    is_paid = False

    def __init__(
        self,
        responder: Callable[[LLMRequest], str] | None = None,
    ) -> None:
        self._responder = responder
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._responder is not None:
            content = self._responder(request)
        else:
            content = '{"status": "ok", "summary": "Mock response"}'

        in_tokens = sum(max(1, len(m.content) // 4) for m in request.messages)
        out_tokens = max(1, len(content) // 4)
        return LLMResponse(
            content=content,
            model=request.model,
            provider=self.provider_name,
            usage=TokenUsageMetrics(
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                total_tokens=in_tokens + out_tokens,
            ),
            estimated_cost_usd=0.0,
            cost_unknown=False,
            latency_ms=1,
        )
