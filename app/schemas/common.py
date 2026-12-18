"""Shared API and domain Pydantic schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    """Consistent structured error payload."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Liveness probe payload."""

    status: str = "ok"
    service: str = "devagent"
    version: str


class ReadinessResponse(BaseModel):
    """Readiness probe payload verifying database connectivity."""

    status: str
    database: str
    provider: str
    allow_paid_api: bool


class ProjectCreateRequest(BaseModel):
    """Request to register a project workspace."""

    name: str = Field(min_length=1, max_length=200)
    root_path: str = Field(min_length=1, max_length=1024)
    description: str | None = Field(default=None, max_length=2000)
    default_test_profile: str = Field(default="pytest", min_length=1, max_length=64)


class ProjectResponse(BaseModel):
    """Public project representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    root_path: str
    description: str | None
    architecture_summary: str | None
    default_test_profile: str
    last_indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TaskCreateRequest(BaseModel):
    """Request to create and optionally execute a task."""

    project_id: UUID
    description: str = Field(min_length=3, max_length=10000)
    title: str | None = Field(default=None, max_length=300)
    auto_run: bool = False


class TaskStepResponse(BaseModel):
    """Planned or executed task step."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_order: int
    agent_name: str
    title: str
    description: str
    status: str
    output_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ApprovalResponse(BaseModel):
    """Approval request or decision record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    action_type: str
    description: str
    status: str
    requested_by: str
    decided_by: str | None
    decision_note: str | None
    created_at: datetime
    decided_at: datetime | None


class ApprovalDecisionRequest(BaseModel):
    """Human decision for a pending task approval."""

    approved: bool
    decided_by: str = Field(default="api_user", min_length=1, max_length=128)
    decision_note: str | None = Field(default=None, max_length=2000)


class TaskResponse(BaseModel):
    """Summary and telemetry for a task."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    title: str
    description: str
    status: str
    complexity: str
    selected_agents: list[str]
    plan_summary: str | None
    final_report: str | None
    error_message: str | None
    revision_cycles: int
    llm_calls_used: int
    total_input_tokens: int
    total_output_tokens: int
    estimated_cost_usd: float | None
    cost_unknown: bool
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    steps: list[TaskStepResponse] = Field(default_factory=list)
    approvals: list[ApprovalResponse] = Field(default_factory=list)


class TaskDiffResponse(BaseModel):
    """Git diff proposed or generated during a task."""

    task_id: UUID
    status: str
    diff: str
