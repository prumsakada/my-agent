"""Unit tests for TaskBudgetGuard and cost-conscious agent selection."""

import time

import pytest

from app.config import Settings
from app.core.budgets import TaskBudgetGuard
from app.core.planner import select_agents_for_request
from app.exceptions import BudgetExceededError


def test_select_agents_for_read_only_request() -> None:
    plan = select_agents_for_request("Explain how the authentication flow works")
    assert plan.requires_code_changes is False
    assert "developer" not in plan.selected_agents
    assert "manager" in plan.selected_agents
    assert "architect" in plan.selected_agents
    assert "security" in plan.selected_agents


def test_select_agents_for_simple_explanation_excludes_heavy_agents() -> None:
    plan = select_agents_for_request("Summarize the repository layout")
    assert plan.requires_code_changes is False
    assert plan.selected_agents == ["manager", "architect"]


def test_select_agents_for_feature_implementation_selects_full_pipeline() -> None:
    plan = select_agents_for_request("Add pagination to the products endpoint and unit tests")
    assert plan.requires_code_changes is True
    assert plan.selected_agents == [
        "manager",
        "architect",
        "developer",
        "tester",
        "security",
        "reviewer",
    ]


def test_budget_guard_enforces_revision_file_patch_and_duration_limits() -> None:
    cfg = Settings(
        _env_file=None,
        max_developer_revision_cycles=2,
        max_changed_files=3,
        max_patch_size_bytes=1024,
        max_task_duration_seconds=10,
    )
    guard = TaskBudgetGuard.from_settings(cfg)
    assert guard.consume_revision_cycle() == 1
    assert guard.consume_revision_cycle() == 2
    with pytest.raises(BudgetExceededError, match="revision cycles"):
        guard.consume_revision_cycle()

    with pytest.raises(BudgetExceededError, match="MAX_CHANGED_FILES"):
        guard.check_patch_limits(changed_files_count=4, patch_bytes=100)

    with pytest.raises(BudgetExceededError, match="MAX_PATCH_SIZE_BYTES"):
        guard.check_patch_limits(changed_files_count=1, patch_bytes=2048)

    guard.started_monotonic = time.monotonic() - 20
    with pytest.raises(BudgetExceededError, match="maximum execution time"):
        guard.check_elapsed()
