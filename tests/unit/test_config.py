"""Unit tests for configuration validation and security defaults."""

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings


def test_default_settings_are_local_only_and_zero_budget() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "ollama"
    assert cfg.allow_paid_api is False
    assert cfg.max_api_budget_usd == 0.0
    assert cfg.max_llm_calls_per_task == 10
    assert cfg.max_output_tokens == 2000


def test_deepseek_blocked_when_paid_api_disabled() -> None:
    with pytest.raises(ValidationError, match="ALLOW_PAID_API=false"):
        Settings(
            _env_file=None,
            llm_provider="deepseek",
            allow_paid_api=False,
            deepseek_api_key=SecretStr("sk-test-secret"),
        )


def test_deepseek_requires_api_key_when_enabled() -> None:
    with pytest.raises(ValidationError, match="DEEPSEEK_API_KEY"):
        Settings(
            _env_file=None,
            llm_provider="deepseek",
            allow_paid_api=True,
            deepseek_api_key=None,
        )


def test_production_requires_api_auth_token() -> None:
    with pytest.raises(ValidationError, match="API_AUTH_TOKEN"):
        Settings(
            _env_file=None,
            app_env="production",
            api_auth_token=None,
        )


def test_remote_sandbox_requires_shared_token() -> None:
    with pytest.raises(ValidationError, match="SANDBOX_SHARED_TOKEN"):
        Settings(
            _env_file=None,
            sandbox_mode="remote_runner",
            sandbox_shared_token=None,
        )


def test_model_for_agent_override_and_fallback() -> None:
    cfg = Settings(
        _env_file=None,
        llm_provider="ollama",
        llm_model="qwen2.5-coder:7b",
        model_architect="qwen2.5-coder:14b",
        model_developer="",
    )
    assert cfg.model_for_agent("architect") == "qwen2.5-coder:14b"
    assert cfg.model_for_agent("developer") == "qwen2.5-coder:7b"
