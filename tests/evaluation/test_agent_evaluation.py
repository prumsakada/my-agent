"""Evaluation tests verifying agent registration, prompt files, and routing."""

from pathlib import Path

from app.agents.registry import AGENT_CLASSES, AgentRegistry
from app.config import Settings
from app.llm.mock import MockLLMProvider
from app.llm.router import LLMRouter


def test_all_six_agents_registered_and_prompt_files_exist() -> None:
    expected = {"manager", "architect", "developer", "tester", "security", "reviewer"}
    assert set(AGENT_CLASSES.keys()) == expected

    cfg = Settings(_env_file=None, llm_provider="mock")
    router = LLMRouter(cfg, provider=MockLLMProvider())
    registry = AgentRegistry(cfg, router)
    assert set(registry.list_names()) == expected

    for agent_name in expected:
        prompt_file = Path("prompts") / f"{agent_name}.md"
        assert prompt_file.exists(), f"Missing prompt file: {prompt_file}"
        loaded = registry.get(agent_name).load_system_prompt()
        assert len(loaded) > 20
