"""Token usage tracking and strict backend API spending budget enforcement."""

from dataclasses import dataclass, field

from app.config import Settings
from app.exceptions import BudgetExceededError, PaidApiBlockedError
from app.llm.interfaces import LLMResponse


@dataclass
class AgentUsageSummary:
    """Aggregated usage metrics for one logical agent within a task."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cost_unknown: bool = False


@dataclass
class UsageTracker:
    """Tracks LLM calls, token usage, and cost while enforcing hard backend limits."""

    max_calls: int
    max_budget_usd: float
    allow_paid_api: bool
    calls_used: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cost_unknown: bool = False
    per_agent: dict[str, AgentUsageSummary] = field(default_factory=dict)

    @classmethod
    def from_settings(cls, settings: Settings) -> "UsageTracker":
        """Build a tracker initialized from validated application settings."""
        return cls(
            max_calls=settings.max_llm_calls_per_task,
            max_budget_usd=settings.max_api_budget_usd,
            allow_paid_api=settings.allow_paid_api,
        )

    def assert_can_call(self, *, is_paid_provider: bool, provider_name: str) -> None:
        """Verify policy and budget BEFORE issuing an LLM request."""
        if is_paid_provider and not self.allow_paid_api:
            raise PaidApiBlockedError(
                f"Provider '{provider_name}' requires paid API access, "
                "which is blocked when ALLOW_PAID_API=false.",
                details={"provider": provider_name},
            )

        if self.calls_used >= self.max_calls:
            raise BudgetExceededError(
                f"Maximum LLM calls per task reached ({self.calls_used}/{self.max_calls}).",
                details={"calls_used": self.calls_used, "max_calls": self.max_calls},
            )

        if is_paid_provider and self.estimated_cost_usd >= self.max_budget_usd:
            raise BudgetExceededError(
                f"Maximum API budget reached (${self.estimated_cost_usd:.6f} >= "
                f"${self.max_budget_usd:.6f}).",
                details={
                    "estimated_cost_usd": self.estimated_cost_usd,
                    "max_budget_usd": self.max_budget_usd,
                },
            )

    def record_response(self, *, agent_name: str, response: LLMResponse) -> None:
        """Record tokens and cost from a completed LLM response and check post-call budget."""
        if response.cached:
            return

        self.calls_used += 1
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens

        if response.cost_unknown:
            self.cost_unknown = True
        elif response.estimated_cost_usd is not None:
            self.estimated_cost_usd += response.estimated_cost_usd

        summary = self.per_agent.setdefault(agent_name, AgentUsageSummary())
        summary.calls += 1
        summary.input_tokens += response.usage.input_tokens
        summary.output_tokens += response.usage.output_tokens
        summary.total_tokens += response.usage.total_tokens
        if response.cost_unknown:
            summary.cost_unknown = True
        elif response.estimated_cost_usd is not None:
            summary.estimated_cost_usd += response.estimated_cost_usd

        if (
            self.allow_paid_api
            and not response.cost_unknown
            and self.max_budget_usd > 0
            and self.estimated_cost_usd > self.max_budget_usd
        ):
            raise BudgetExceededError(
                f"API spending limit exceeded (${self.estimated_cost_usd:.6f} > "
                f"${self.max_budget_usd:.6f}).",
                details={
                    "estimated_cost_usd": self.estimated_cost_usd,
                    "max_budget_usd": self.max_budget_usd,
                },
            )
