"""Local Ollama LLM provider adapter using OpenAI-compatible API."""

from openai import OpenAI

from app.config import Settings
from app.llm.interfaces import LLMProvider, LLMRequest, LLMResponse
from app.llm.openai_compat import call_openai_compatible


class OllamaProvider(LLMProvider):
    """Local Ollama model adapter (zero API cost)."""

    provider_name = "ollama"
    is_paid = False

    def __init__(self, settings: Settings, *, client: OpenAI | None = None) -> None:
        self.settings = settings
        base_url = settings.llm_base_url.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url = f"{base_url}/v1"
        api_key = (
            settings.llm_api_key.get_secret_value()
            if settings.llm_api_key is not None
            else "ollama"
        )
        self.client = client or OpenAI(
            base_url=base_url,
            api_key=api_key,
            max_retries=0,
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        return call_openai_compatible(
            client=self.client,
            provider_name=self.provider_name,
            request=request,
            max_retries=self.settings.llm_max_retries,
            input_cost_per_1m=0.0,
            output_cost_per_1m=0.0,
            is_free_local=True,
        )
