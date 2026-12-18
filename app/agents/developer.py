"""Developer Agent: proposes minimal, convention-aligned code edits."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class ProposedFileEdit(BaseModel):
    """A single proposed file modification or creation."""

    path: str
    action: str = "modify"  # modify | create | delete
    content: str = ""
    rationale: str = ""


class DeveloperOutput(BaseModel):
    """Structured code changes proposed by DeveloperAgent."""

    summary: str
    edits: list[ProposedFileEdit] = Field(default_factory=list)


class DeveloperAgent(BaseAgent[DeveloperOutput]):
    name = "developer"
    output_schema = DeveloperOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        snippets = "\n\n".join(
            f"--- {path} ---\n{content[:2000]}"
            for path, content in list(context.relevant_files.items())[:6]
        )
        feedback = (
            f"\nPrevious review/test feedback:\n{context.review_feedback[:1000]}"
            if context.review_feedback
            else ""
        )
        return (
            f"Request: {context.request_description}\n"
            f"Approved plan:\n{context.plan_summary[:1200]}\n"
            f"Relevant files:\n{snippets or '(none)'}"
            f"{feedback}\n\n"
            "Return JSON with keys: summary (str), edits (list of objects with "
            "path, action ['modify'|'create'|'delete'], content, rationale)."
        )
