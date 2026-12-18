"""Central registry for all six logical DevAgent agents."""

from app.agents.architect import ArchitectAgent
from app.agents.base import BaseAgent
from app.agents.developer import DeveloperAgent
from app.agents.manager import ManagerAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.security import SecurityAgent
from app.agents.tester import TesterAgent
from app.config import Settings
from app.exceptions import NotFoundError
from app.llm.router import LLMRouter

AGENT_CLASSES: dict[str, type[BaseAgent]] = {  # type: ignore[type-arg]
    "manager": ManagerAgent,
    "architect": ArchitectAgent,
    "developer": DeveloperAgent,
    "tester": TesterAgent,
    "security": SecurityAgent,
    "reviewer": ReviewerAgent,
}


class AgentRegistry:
    """Instantiates and serves the six logical agents for an orchestration run."""

    def __init__(self, settings: Settings, router: LLMRouter) -> None:
        self._agents: dict[str, BaseAgent] = {  # type: ignore[type-arg]
            name: cls(settings=settings, router=router) for name, cls in AGENT_CLASSES.items()
        }

    def get(self, name: str) -> BaseAgent:  # type: ignore[type-arg]
        key = name.lower()
        if key not in self._agents:
            raise NotFoundError(f"Agent '{name}' is not registered.")
        return self._agents[key]

    def list_names(self) -> list[str]:
        return sorted(self._agents.keys())
