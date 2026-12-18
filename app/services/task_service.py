"""Service layer for task lifecycle, orchestration, diffs, and human approvals."""

from uuid import UUID

from app.config import Settings, get_settings
from app.core.orchestrator import TaskOrchestrator
from app.core.state_machine import TERMINAL_STATES, TaskState, TaskStateMachine
from app.database.models.audit import Approval
from app.database.models.task import Task
from app.database.repositories.audit_repo import AuditRepository
from app.database.repositories.memory_repo import MemoryRepository
from app.database.repositories.project_repo import ProjectRepository
from app.database.repositories.task_repo import TaskRepository
from app.exceptions import InvalidStateTransitionError, NotFoundError
from app.llm.interfaces import LLMProvider
from app.tools.sandbox_client import SandboxClient


class TaskService:
    """Coordinates task persistence, orchestration, diffs, and human approvals."""

    def __init__(
        self,
        task_repo: TaskRepository,
        project_repo: ProjectRepository,
        audit_repo: AuditRepository,
        memory_repo: MemoryRepository | None = None,
    ) -> None:
        self.task_repo = task_repo
        self.project_repo = project_repo
        self.audit_repo = audit_repo
        self.memory_repo = memory_repo or MemoryRepository(task_repo.session)

    def create_task(
        self,
        *,
        project_id: UUID,
        description: str,
        title: str | None = None,
    ) -> Task:
        """Create a new task in CREATED state for an existing project."""
        project = self.project_repo.get_by_id(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")

        derived_title = (title or description.strip().splitlines()[0])[:280].strip()
        return self.task_repo.create(
            project_id=project.id,
            title=derived_title or "Untitled task",
            description=description.strip(),
        )

    def run_task(
        self,
        task_id: UUID,
        *,
        settings: Settings | None = None,
        llm_provider: LLMProvider | None = None,
        sandbox_client: SandboxClient | None = None,
    ) -> Task:
        """Execute a task through the DevAgent orchestrator."""
        cfg = settings or get_settings()
        orchestrator = TaskOrchestrator(
            settings=cfg,
            task_repo=self.task_repo,
            project_repo=self.project_repo,
            audit_repo=self.audit_repo,
            memory_repo=self.memory_repo,
            llm_provider=llm_provider,
            sandbox_client=sandbox_client,
        )
        return orchestrator.run_task(task_id)

    def get_task(self, task_id: UUID, *, include_relations: bool = True) -> Task:
        task = self.task_repo.get_by_id(task_id, include_relations=include_relations)
        if task is None:
            raise NotFoundError(f"Task {task_id} not found.")
        return task

    def cancel_task(self, task_id: UUID, *, reason: str = "Cancelled by user") -> Task:
        """Cancel a non-terminal task safely."""
        task = self.get_task(task_id, include_relations=False)
        TaskStateMachine.validate_transition(task.status, TaskState.CANCELLED)
        updated = self.task_repo.update_status(
            task.id,
            TaskState.CANCELLED.value,
            error_message=reason,
            completed=True,
        )
        assert updated is not None
        return updated

    def get_task_diff(self, task_id: UUID) -> str:
        """Return proposed or generated Git diff for a task."""
        task = self.get_task(task_id, include_relations=False)
        return task.proposed_diff or ""

    def decide_approval(
        self,
        task_id: UUID,
        *,
        approved: bool,
        decided_by: str = "user",
        decision_note: str | None = None,
    ) -> tuple[Task, list[Approval]]:
        """Approve or reject pending approval requests for a task and apply/revert edits."""
        task = self.get_task(task_id, include_relations=True)
        pending = self.audit_repo.get_pending_approvals(task.id)
        if not pending:
            raise NotFoundError(f"No pending approvals found for task {task_id}.")

        project = self.project_repo.get_by_id(task.project_id)
        if project is not None:
            TaskOrchestrator.apply_or_revert_on_approval(
                workspace_root=project.root_path,
                messages=list(task.messages),
                approved=approved,
            )

        decided: list[Approval] = []
        for approval in pending:
            updated_approval = self.audit_repo.decide_approval(
                approval.id,
                approved=approved,
                decided_by=decided_by,
                decision_note=decision_note,
            )
            if updated_approval is not None:
                decided.append(updated_approval)

        if approved:
            if task.status == TaskState.WAITING_FOR_HUMAN_APPROVAL.value:
                TaskStateMachine.validate_transition(task.status, TaskState.COMPLETED)
                self.task_repo.update_status(
                    task.id,
                    TaskState.COMPLETED.value,
                    completed=True,
                )
        else:
            if TaskState(task.status) not in TERMINAL_STATES:
                TaskStateMachine.validate_transition(task.status, TaskState.CANCELLED)
                self.task_repo.update_status(
                    task.id,
                    TaskState.CANCELLED.value,
                    error_message=decision_note or "Rejected by human reviewer.",
                    completed=True,
                )

        refreshed = self.get_task(task_id, include_relations=True)
        return refreshed, decided

    def recover_interrupted_tasks(self) -> list[Task]:
        """Mark tasks that were left mid-execution across a process restart as BLOCKED."""
        unfinished = self.task_repo.list_unfinished()
        recovered: list[Task] = []
        recoverable_running_states = {
            TaskState.PLANNING.value,
            TaskState.PLAN_REVIEW.value,
            TaskState.IMPLEMENTING.value,
            TaskState.TESTING.value,
            TaskState.SECURITY_REVIEW.value,
            TaskState.CODE_REVIEW.value,
        }
        for task in unfinished:
            if task.status in recoverable_running_states:
                try:
                    TaskStateMachine.validate_transition(task.status, TaskState.BLOCKED)
                    updated = self.task_repo.update_status(
                        task.id,
                        TaskState.BLOCKED.value,
                        error_message="Process restarted while task was in progress.",
                    )
                    if updated is not None:
                        recovered.append(updated)
                except InvalidStateTransitionError:
                    continue
        return recovered
