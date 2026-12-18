"""Manager Agent: request triage, requirements check, step breakdown, and final report."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class ManagerOutput(BaseModel):
    """Structured planning or summary decision from ManagerAgent."""

    understood_goal: str
    missing_requirements: list[str] = Field(default_factory=list)
    recommended_agents: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    final_summary: str = ""


class ManagerAgent(BaseAgent[ManagerOutput]):
    name = "manager"
    output_schema = ManagerOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        files_preview = ", ".join(context.file_tree[:25]) or "(none)"
        memories = "\n".join(f"- {m[:200]}" for m in context.relevant_memories[:3]) or "(none)"
        return (
            f"Project: {context.project_name}\n"
            f"Request: {context.request_description}\n"
            f"Top files: {files_preview}\n"
            f"Relevant memories:\n{memories}\n\n"
            "Return JSON with keys: understood_goal, missing_requirements (list), "
            "recommended_agents (subset of manager,architect,developer,tester,security,reviewer), "
            "steps (list), final_summary."
        )
