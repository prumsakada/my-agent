"""Task workflow state machine with strict transition validation."""

from enum import StrEnum

from app.exceptions import InvalidStateTransitionError


class TaskState(StrEnum):
    """Supported lifecycle states for a DevAgent task."""

    CREATED = "CREATED"
    PLANNING = "PLANNING"
    PLAN_REVIEW = "PLAN_REVIEW"
    IMPLEMENTING = "IMPLEMENTING"
    TESTING = "TESTING"
    SECURITY_REVIEW = "SECURITY_REVIEW"
    CODE_REVIEW = "CODE_REVIEW"
    WAITING_FOR_HUMAN_APPROVAL = "WAITING_FOR_HUMAN_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


TERMINAL_STATES: frozenset[TaskState] = frozenset(
    {
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELLED,
        TaskState.BUDGET_EXCEEDED,
    }
)

_FAILURE_OR_INTERRUPT: frozenset[TaskState] = frozenset(
    {
        TaskState.FAILED,
        TaskState.CANCELLED,
        TaskState.BLOCKED,
        TaskState.BUDGET_EXCEEDED,
    }
)

ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.CREATED: frozenset(
        {
            TaskState.PLANNING,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.PLANNING: frozenset(
        {
            TaskState.PLAN_REVIEW,
            TaskState.IMPLEMENTING,
            TaskState.SECURITY_REVIEW,
            TaskState.CODE_REVIEW,
            TaskState.COMPLETED,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.PLAN_REVIEW: frozenset(
        {
            TaskState.IMPLEMENTING,
            TaskState.TESTING,
            TaskState.SECURITY_REVIEW,
            TaskState.CODE_REVIEW,
            TaskState.COMPLETED,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.IMPLEMENTING: frozenset(
        {
            TaskState.TESTING,
            TaskState.SECURITY_REVIEW,
            TaskState.CODE_REVIEW,
            TaskState.WAITING_FOR_HUMAN_APPROVAL,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.TESTING: frozenset(
        {
            TaskState.IMPLEMENTING,  # Revision cycle when tests fail
            TaskState.SECURITY_REVIEW,
            TaskState.CODE_REVIEW,
            TaskState.WAITING_FOR_HUMAN_APPROVAL,
            TaskState.COMPLETED,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.SECURITY_REVIEW: frozenset(
        {
            TaskState.IMPLEMENTING,  # Revision cycle when security finds issues
            TaskState.CODE_REVIEW,
            TaskState.WAITING_FOR_HUMAN_APPROVAL,
            TaskState.COMPLETED,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.CODE_REVIEW: frozenset(
        {
            TaskState.IMPLEMENTING,  # Revision cycle when reviewer requests changes
            TaskState.WAITING_FOR_HUMAN_APPROVAL,
            TaskState.COMPLETED,
            *_FAILURE_OR_INTERRUPT,
        }
    ),
    TaskState.WAITING_FOR_HUMAN_APPROVAL: frozenset(
        {
            TaskState.IMPLEMENTING,
            TaskState.TESTING,
            TaskState.COMPLETED,
            TaskState.CANCELLED,
            TaskState.FAILED,
            TaskState.BLOCKED,
        }
    ),
    TaskState.BLOCKED: frozenset(
        {
            TaskState.PLANNING,
            TaskState.IMPLEMENTING,
            TaskState.CANCELLED,
            TaskState.FAILED,
        }
    ),
    TaskState.COMPLETED: frozenset(),
    TaskState.FAILED: frozenset(),
    TaskState.CANCELLED: frozenset(),
    TaskState.BUDGET_EXCEEDED: frozenset(),
}


class TaskStateMachine:
    """Enforces legal task workflow transitions."""

    @staticmethod
    def validate_transition(current: str | TaskState, target: str | TaskState) -> TaskState:
        """Validate and return target TaskState or raise InvalidStateTransitionError."""
        try:
            current_state = TaskState(current)
            target_state = TaskState(target)
        except ValueError as exc:
            raise InvalidStateTransitionError(
                f"Unknown task state in transition {current!r} -> {target!r}",
                details={"current": str(current), "target": str(target)},
            ) from exc

        allowed = ALLOWED_TRANSITIONS.get(current_state, frozenset())
        if target_state not in allowed:
            raise InvalidStateTransitionError(
                f"Invalid state transition from {current_state.value} to {target_state.value}",
                details={"current": current_state.value, "target": target_state.value},
            )
        return target_state

    @staticmethod
    def is_terminal(state: str | TaskState) -> bool:
        """Return True if the given state is terminal."""
        try:
            return TaskState(state) in TERMINAL_STATES
        except ValueError:
            return False
