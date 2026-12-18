"""Architect Agent: codebase inspection and minimal implementation plan design."""

from pydantic import BaseModel, Field

from app.agents.base import AgentContext, BaseAgent


class ArchitectOutput(BaseModel):
    """Structured architectural plan from ArchitectAgent."""

    architecture_notes: str
    target_files: list[str] = Field(default_factory=list)
    implementation_plan: list[str] = Field(default_factory=list)
    risks_and_side_effects: list[str] = Field(default_factory=list)


class ArchitectAgent(BaseAgent[ArchitectOutput]):
    name = "architect"
    output_schema = ArchitectOutput

    def build_user_prompt(self, context: AgentContext) -> str:
        files_preview = ", ".join(context.file_tree[:40]) or "(none)"
        snippets = "\n\n".join(
            f"--- {path} ---\n{content[:1200]}"
            for path, content in list(context.relevant_files.items())[:5]
        )
        return (
            f"Project: {context.project_name}\n"
            f"Architecture summary: {context.architecture_summary[:600] or '(none)'}\n"
            f"Request: {context.request_description}\n"
            f"Files: {files_preview}\n"
            f"Relevant file excerpts:\n{snippets or '(none)'}\n\n"
            "Return JSON with keys: architecture_notes, target_files (list), "
            "implementation_plan (list), risks_and_side_effects (list)."
        )
