"""Application configuration validated via Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProviderName = Literal["ollama", "deepseek", "mock"]
EmbeddingProviderName = Literal["none", "ollama", "openai_compatible", "mock"]
SandboxMode = Literal["disabled", "remote_runner"]
AppEnv = Literal["development", "test", "production"]


class Settings(BaseSettings):
    """Centralized, validated runtime settings for DevAgent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_env: AppEnv = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = False
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_auth_token: SecretStr | None = None
    api_rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)

    # Database
    database_url: str = "sqlite+pysqlite:///./.devagent/devagent.db"

    # LLM Provider Configuration (safe local-only defaults)
    llm_provider: LLMProviderName = "ollama"
    llm_model: str = "qwen2.5-coder:7b"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr | None = None

    # DeepSeek Configuration (paid external API)
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"
    deepseek_input_cost_per_1m_usd: float | None = Field(default=None, ge=0.0)
    deepseek_output_cost_per_1m_usd: float | None = Field(default=None, ge=0.0)

    # Per-agent model overrides (defaults to llm_model / provider model if empty)
    model_manager: str | None = None
    model_architect: str | None = None
    model_developer: str | None = None
    model_tester: str | None = None
    model_security: str | None = None
    model_reviewer: str | None = None

    # Budget and Execution Limits (enforced by backend code)
    allow_paid_api: bool = False
    max_api_budget_usd: float = Field(default=0.0, ge=0.0)
    max_llm_calls_per_task: int = Field(default=10, ge=1, le=200)
    max_developer_revision_cycles: int = Field(default=3, ge=1, le=20)
    max_task_duration_seconds: int = Field(default=900, ge=10, le=86400)
    llm_request_timeout_seconds: int = Field(default=90, ge=5, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    max_output_tokens: int = Field(default=2000, ge=64, le=32000)
    max_tool_output_bytes: int = Field(default=20480, ge=512, le=1048576)
    max_changed_files: int = Field(default=30, ge=1, le=500)
    max_patch_size_bytes: int = Field(default=512000, ge=1024, le=10485760)
    max_concurrent_tasks: int = Field(default=1, ge=1, le=32)

    # Memory / Embeddings
    embedding_provider: EmbeddingProviderName = "none"
    embedding_model: str = "nomic-embed-text"
    embedding_base_url: str = "http://localhost:11434/v1"
    embedding_api_key: SecretStr | None = None
    embedding_dimensions: int = Field(default=768, ge=32, le=4096)

    # Sandbox Runner
    sandbox_mode: SandboxMode = "disabled"
    sandbox_runner_url: str = "http://127.0.0.1:9000"
    sandbox_shared_token: SecretStr | None = None
    sandbox_timeout_seconds: int = Field(default=120, ge=5, le=900)
    sandbox_max_output_bytes: int = Field(default=20480, ge=512, le=1048576)

    # Prompts directory
    prompts_dir: str = "prompts"

    @model_validator(mode="after")
    def validate_security_and_budget_invariants(self) -> "Settings":
        """Enforce secure defaults across environment, API auth, and paid LLM usage."""
        # Normalize empty optional strings to None
        for attr in (
            "model_manager",
            "model_architect",
            "model_developer",
            "model_tester",
            "model_security",
            "model_reviewer",
        ):
            val = getattr(self, attr)
            if isinstance(val, str) and not val.strip():
                setattr(self, attr, None)

        if not self.allow_paid_api and self.llm_provider == "deepseek":
            raise ValueError(
                "LLM_PROVIDER=deepseek is blocked when ALLOW_PAID_API=false. "
                "Use LLM_PROVIDER=ollama for local-only mode or explicitly enable "
                "ALLOW_PAID_API=true."
            )

        if self.allow_paid_api and self.llm_provider == "deepseek":
            key_val = (
                self.deepseek_api_key.get_secret_value().strip()
                if self.deepseek_api_key is not None
                else ""
            )
            if not key_val:
                raise ValueError(
                    "DEEPSEEK_API_KEY must be set when LLM_PROVIDER=deepseek "
                    "and ALLOW_PAID_API=true."
                )

        if self.app_env == "production":
            if self.api_auth_token is None or not self.api_auth_token.get_secret_value().strip():
                raise ValueError("API_AUTH_TOKEN is required when APP_ENV=production.")

        if self.sandbox_mode == "remote_runner":
            if (
                self.sandbox_shared_token is None
                or not self.sandbox_shared_token.get_secret_value().strip()
            ):
                raise ValueError(
                    "SANDBOX_SHARED_TOKEN is required when SANDBOX_MODE=remote_runner."
                )

        return self

    def model_for_agent(self, agent_name: str) -> str:
        """Return the configured model name for a logical agent."""
        override = getattr(self, f"model_{agent_name.lower()}", None)
        if override:
            return str(override)
        if self.llm_provider == "deepseek":
            return self.deepseek_model
        return self.llm_model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear cached settings (primarily for testing)."""
    get_settings.cache_clear()
