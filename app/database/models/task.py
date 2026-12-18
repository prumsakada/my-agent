"""Task and TaskStep ORM models."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now
from app.database.types import json_variant


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A software engineering task executed by the DevAgent orchestrator."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_project_status", "project_id", "status"),
        Index("ix_tasks_created_at", "created_at"),
    )

    project_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(64), default="CREATED", nullable=False, index=True)
    complexity: Mapped[str] = mapped_column(String(32), default="medium", nullable=False)
    selected_agents: Mapped[list[str]] = mapped_column(json_variant(), default=list, nullable=False)
    plan_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_diff: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_report: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    revision_cycles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    llm_calls_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_unknown: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="tasks")  # type: ignore[name-defined]  # noqa: F821
    steps: Mapped[list["TaskStep"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="TaskStep.step_order"
    )
    agent_runs: Mapped[list["AgentRun"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="task", cascade="all, delete-orphan"
    )
    messages: Mapped[list["Message"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="task", cascade="all, delete-orphan"
    )
    tool_calls: Mapped[list["ToolCall"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="task", cascade="all, delete-orphan"
    )
    approvals: Mapped[list["Approval"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="task", cascade="all, delete-orphan"
    )
    token_usages: Mapped[list["TokenUsage"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="task", cascade="all, delete-orphan"
    )


class TaskStep(Base, UUIDPrimaryKeyMixin):
    """Individual planned step within a task."""

    __tablename__ = "task_steps"
    __table_args__ = (Index("ix_task_steps_task_order", "task_id", "step_order"),)

    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    output_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    task: Mapped["Task"] = relationship(back_populates="steps")
