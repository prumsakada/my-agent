"""Optional live LLM integration test (skipped unless DEVAGENT_RUN_LIVE_TESTS=1)."""

import os

import pytest

from app.config import Settings
from app.llm.interfaces import ChatMessage
from app.llm.router import LLMRouter


@pytest.mark.live_llm
@pytest.mark.skipif(
    os.environ.get("DEVAGENT_RUN_LIVE_TESTS") != "1",
    reason="Live LLM provider tests are disabled by default.",
)
def test_live_configured_provider_completion() -> None:
    cfg = Settings()
    router = LLMRouter(cfg)
    resp = router.complete(
        agent_name="manager",
        messages=[ChatMessage(role="user", content="Reply with one word: ok")],
        max_tokens=16,
    )
    assert resp.content.strip()
