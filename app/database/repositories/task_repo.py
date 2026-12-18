"""Repository for Task and TaskStep persistence."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database.base import utc_now
from app.database.models.task import Task, TaskStep


class TaskRepository:
    """Data access layer for Task and TaskStep records."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        project_id: UUID,
        title: str,
        description: str,
        complexity: str = "medium",
        selected_agents: list[str] | None = None,
    ) -> Task:
        task = Task(
            project_id=project_id,
            title=title,
            description=description,
            status="CREATED",
            complexity=complexity,
            selected_agents=selected_agents or [],
        )
        self.session.add(task)
        self.session.commit()
        self.session.refresh(task)
        return task

    def get_by_id(self, task_id: UUID, *, include_relations: bool = False) -> Task | None:
        if not include_relations:
            return self.session.get(Task, task_id)
        stmt = (
            select(Task)
            .where(Task.id == task_id)
            .options(
                selectinload(Task.steps),
                selectinload(Task.approvals),
                selectinload(Task.agent_runs),
                selectinload(Task.tool_calls),
                selectinload(Task.token_usages),
            )
        )
        return self.session.scalar(stmt)

    def list_by_project(self, project_id: UUID, limit: int = 50) -> list[Task]:
        stmt = (
            select(Task)
            .where(Task.project_id == project_id)
            .order_by(Task.created_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def list_unfinished(self) -> list[Task]:
        terminal = {"COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXCEEDED"}
        stmt = select(Task).where(Task.status.not_in(terminal)).order_by(Task.created_at.asc())
        return list(self.session.scalars(stmt).all())

    def update_status(
        self,
        task_id: UUID,
        status: str,
        *,
        error_message: str | None = None,
        completed: bool = False,
    ) -> Task | None:
        task = self.get_by_id(task_id)
        if task is None:
            return None
        task.status = status
        if error_message is not None:
            task.error_message = error_message
        if completed:
            task.completed_at = utc_now()
        self.session.commit()
        self.session.refresh(task)
        return task

    def save(self, task: Task) -> Task:
        self.session.add(task)
        self.session.commit()
        self.session.refresh(task)
        return task

    def add_step(
        self,
        *,
        task_id: UUID,
        step_order: int,
        agent_name: str,
        title: str,
        description: str = "",
        status: str = "pending",
    ) -> TaskStep:
        step = TaskStep(
            task_id=task_id,
            step_order=step_order,
            agent_name=agent_name,
            title=title,
            description=description,
            status=status,
        )
        self.session.add(step)
        self.session.commit()
        self.session.refresh(step)
        return step

    def update_step(
        self,
        step_id: UUID,
        *,
        status: str,
        output_summary: str | None = None,
    ) -> TaskStep | None:
        step = self.session.get(TaskStep, step_id)
        if step is None:
            return None
        step.status = status
        if status == "in_progress" and step.started_at is None:
            step.started_at = utc_now()
        if status in {"completed", "failed", "skipped"}:
            step.finished_at = utc_now()
        if output_summary is not None:
            step.output_summary = output_summary
        self.session.commit()
        self.session.refresh(step)
        return step
