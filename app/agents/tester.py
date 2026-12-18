"""Tester Agent: selects test targets and analyzes actual execution evidence."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class TesterOutput(BaseModel):
    """Structured test analysis produced from real sandbox execution output."""

    passed: bool
    summary: str
    failing_tests: list[str] = Field(default_factory=list)
    recommended_fixes: list[str] = Field(default_factory=list)


class TesterAgent(BaseAgent[TesterOutput]):
    name = "tester"
    output_schema = TesterOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        return (
            f"Request: {context.request_description}\n"
            f"Diff summary:\n{context.proposed_diff[:1500] or '(no diff)'}\n"
            f"Actual test output:\n{context.test_output[:2500] or '(not executed)'}\n"
            f"Actual linter output:\n{context.lint_output[:1000] or '(not executed)'}\n\n"
            "Return JSON with keys: passed (bool; true ONLY if actual test output shows success), "
            "summary (str), failing_tests (list), recommended_fixes (list)."
        )
