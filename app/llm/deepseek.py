"""DeepSeek paid LLM provider adapter using OpenAI-compatible SDK."""

from openai import OpenAI

from app.config import Settings
from app.exceptions import PaidApiBlockedError
from app.llm.interfaces import LLMProvider, LLMRequest, LLMResponse
from app.llm.openai_compat import call_openai_compatible


class DeepSeekProvider(LLMProvider):
    """DeepSeek API adapter with explicit paid-mode guard and cost tracking."""

    provider_name = "deepseek"
    is_paid = True

    def __init__(self, settings: Settings, *, client: OpenAI | None = None) -> None:
        self.settings = settings
        api_key = (
            settings.deepseek_api_key.get_secret_value()
            if settings.deepseek_api_key is not None
            else ""
        )
        self.client = client or OpenAI(
            base_url=settings.deepseek_base_url.rstrip("/"),
            api_key=api_key or "missing-key",
            max_retries=0,
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        if not self.settings.allow_paid_api:
            raise PaidApiBlockedError(
                "Refusing DeepSeek API request because ALLOW_PAID_API=false."
            )
        return call_openai_compatible(
            client=self.client,
            provider_name=self.provider_name,
            request=request,
            max_retries=self.settings.llm_max_retries,
            input_cost_per_1m=self.settings.deepseek_input_cost_per_1m_usd,
            output_cost_per_1m=self.settings.deepseek_output_cost_per_1m_usd,
            is_free_local=False,
        )
