"""Unit tests for the task workflow state machine."""

import itertools

import pytest

from app.core.state_machine import TaskState, TaskStateMachine
from app.exceptions import InvalidStateTransitionError


def test_valid_full_workflow_transitions() -> None:
    sequence = [
        TaskState.CREATED,
        TaskState.PLANNING,
        TaskState.PLAN_REVIEW,
        TaskState.IMPLEMENTING,
        TaskState.TESTING,
        TaskState.SECURITY_REVIEW,
        TaskState.CODE_REVIEW,
        TaskState.WAITING_FOR_HUMAN_APPROVAL,
        TaskState.COMPLETED,
    ]
    for current, target in itertools.pairwise(sequence):
        assert TaskStateMachine.validate_transition(current, target) == target


def test_invalid_skip_from_created_to_completed_rejected() -> None:
    with pytest.raises(InvalidStateTransitionError):
        TaskStateMachine.validate_transition(TaskState.CREATED, TaskState.COMPLETED)


def test_terminal_states_cannot_transition() -> None:
    for terminal in (
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELLED,
        TaskState.BUDGET_EXCEEDED,
    ):
        assert TaskStateMachine.is_terminal(terminal)
        with pytest.raises(InvalidStateTransitionError):
            TaskStateMachine.validate_transition(terminal, TaskState.PLANNING)
