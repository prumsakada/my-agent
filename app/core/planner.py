"""Task complexity classification and cost-conscious agent selection."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutionPlanSelection:
    """Selected agents and complexity tier for a task."""

    complexity: str
    selected_agents: list[str]
    requires_code_changes: bool


_READ_ONLY_VERBS = (
    "explain",
    "analyze",
    "inspect",
    "review",
    "summarize",
    "audit",
    "describe",
    "find",
    "list",
    "what does",
    "how does",
)

_DOCS_OR_TRIVIAL_MARKERS = ("readme", "docstring", "comment", "typo", "documentation", "docs")
_SECURITY_MARKERS = ("auth", "security", "password", "token", "jwt", "secret", "permission", "sql")


def select_agents_for_request(description: str) -> ExecutionPlanSelection:
    """Select the minimal set of specialist agents needed for the request."""
    lowered = description.strip().lower()

    is_read_only = any(
        lowered.startswith(v) or f" {v} " in f" {lowered} " for v in _READ_ONLY_VERBS
    )
    has_write_intent = any(
        w in lowered
        for w in (
            "add",
            "implement",
            "create",
            "fix",
            "refactor",
            "update",
            "change",
            "modify",
            "write",
            "remove",
            "build",
        )
    )

    if is_read_only and not has_write_intent:
        if any(m in lowered for m in _SECURITY_MARKERS):
            return ExecutionPlanSelection(
                complexity="low",
                selected_agents=["manager", "architect", "security"],
                requires_code_changes=False,
            )
        return ExecutionPlanSelection(
            complexity="low",
            selected_agents=["manager", "architect"],
            requires_code_changes=False,
        )

    if any(m in lowered for m in _DOCS_OR_TRIVIAL_MARKERS) and len(lowered) < 120:
        return ExecutionPlanSelection(
            complexity="low",
            selected_agents=["manager", "architect", "developer", "reviewer"],
            requires_code_changes=True,
        )

    if any(m in lowered for m in _SECURITY_MARKERS) or len(lowered) >= 120:
        return ExecutionPlanSelection(
            complexity="high",
            selected_agents=["manager", "architect", "developer", "tester", "security", "reviewer"],
            requires_code_changes=True,
        )

    return ExecutionPlanSelection(
        complexity="medium",
        selected_agents=["manager", "architect", "developer", "tester", "security", "reviewer"],
        requires_code_changes=True,
    )
