"""Security Agent: reviews diffs and configuration for security vulnerabilities."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class SecurityFinding(BaseModel):
    """A concrete security risk identified in proposed changes."""

    severity: str  # low | medium | high | critical
    title: str
    location: str = ""
    recommendation: str = ""


class SecurityOutput(BaseModel):
    """Structured security assessment from SecurityAgent."""

    approved: bool
    summary: str
    findings: list[SecurityFinding] = Field(default_factory=list)


class SecurityAgent(BaseAgent[SecurityOutput]):
    name = "security"
    output_schema = SecurityOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        return (
            f"Request: {context.request_description}\n"
            f"Proposed diff:\n{context.proposed_diff[:3000] or '(no diff)'}\n\n"
            "Return JSON with keys: approved (bool), summary (str), findings "
            "(list of {severity, title, location, recommendation})."
        )
