"""Reviewer Agent: checks code quality, requirements coverage, and maintainability."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class ReviewerOutput(BaseModel):
    """Structured code review verdict from ReviewerAgent."""

    approved: bool
    summary: str
    issues: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class ReviewerAgent(BaseAgent[ReviewerOutput]):
    name = "reviewer"
    output_schema = ReviewerOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        return (
            f"Request: {context.request_description}\n"
            f"Plan:\n{context.plan_summary[:800]}\n"
            f"Proposed diff:\n{context.proposed_diff[:3000] or '(no diff)'}\n"
            f"Test output summary:\n{context.test_output[:800] or '(none)'}\n\n"
            "Return JSON with keys: approved (bool), summary (str), "
            "issues (list), suggestions (list)."
        )
