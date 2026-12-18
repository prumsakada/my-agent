"""Separate embedding-provider interface (independent of chat completion providers)."""

import hashlib
from abc import ABC, abstractmethod

from openai import OpenAI

from app.config import Settings
from app.exceptions import ProviderError


class EmbeddingProvider(ABC):
    """Abstract interface for embedding generation (optional for DevAgent)."""

    provider_name: str
    model_name: str
    dimensions: int

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        """Generate an embedding vector of length self.dimensions."""


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """Embedding provider using an OpenAI-compatible embeddings endpoint (e.g. Ollama)."""

    def __init__(self, settings: Settings, *, client: OpenAI | None = None) -> None:
        self.provider_name = settings.embedding_provider
        self.model_name = settings.embedding_model
        self.dimensions = settings.embedding_dimensions
        base_url = settings.embedding_base_url.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url = f"{base_url}/v1"
        api_key = (
            settings.embedding_api_key.get_secret_value()
            if settings.embedding_api_key is not None
            else "ollama"
        )
        self.client = client or OpenAI(base_url=base_url, api_key=api_key, max_retries=1)

    def embed(self, text: str) -> list[float]:
        try:
            resp = self.client.embeddings.create(model=self.model_name, input=text[:4000])
            vec = [float(x) for x in resp.data[0].embedding]
        except Exception as exc:
            raise ProviderError(
                f"Embedding generation failed: {exc}",
                provider=self.provider_name,
                retryable=False,
            ) from exc

        if len(vec) != self.dimensions:
            raise ProviderError(
                f"Embedding dimension mismatch: expected {self.dimensions}, got {len(vec)}",
                provider=self.provider_name,
                retryable=False,
            )
        return vec


class DeterministicMockEmbeddingProvider(EmbeddingProvider):
    """Offline deterministic embedding provider for unit/integration tests."""

    provider_name = "mock"
    model_name = "mock-embed"

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        values = [0.0] * self.dimensions
        tokens = [t for t in text.lower().split() if t]
        if not tokens:
            tokens = [text.lower()]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            values[idx] += sign
        norm = sum(v * v for v in values) ** 0.5 or 1.0
        return [v / norm for v in values]


def build_embedding_provider(settings: Settings) -> EmbeddingProvider | None:
    """Return configured EmbeddingProvider or None when embeddings are disabled."""
    if settings.embedding_provider == "none":
        return None
    if settings.embedding_provider == "mock":
        return DeterministicMockEmbeddingProvider(dimensions=settings.embedding_dimensions)
    if settings.embedding_provider in {"ollama", "openai_compatible"}:
        return OpenAICompatibleEmbeddingProvider(settings)
    return None
