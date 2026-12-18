"""Task lifecycle, diff, cancellation, and approval API routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import get_task_service, require_api_auth
from app.schemas import (
    ApprovalDecisionRequest,
    ApprovalResponse,
    TaskCreateRequest,
    TaskDiffResponse,
    TaskResponse,
)
from app.services.task_service import TaskService

router = APIRouter(
    prefix="/api/v1/tasks",
    tags=["tasks"],
    dependencies=[Depends(require_api_auth)],
)


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreateRequest,
    request: Request,
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    task = service.create_task(
        project_id=payload.project_id,
        description=payload.description,
        title=payload.title,
    )
    if payload.auto_run:
        service.run_task(task.id, settings=request.app.state.settings)
    hydrated = service.get_task(task.id, include_relations=True)
    return TaskResponse.model_validate(hydrated)


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(
    task_id: UUID,
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    task = service.get_task(task_id, include_relations=True)
    return TaskResponse.model_validate(task)


@router.post("/{task_id}/cancel", response_model=TaskResponse)
def cancel_task(
    task_id: UUID,
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskResponse:
    task = service.cancel_task(task_id)
    hydrated = service.get_task(task.id, include_relations=True)
    return TaskResponse.model_validate(hydrated)


@router.get("/{task_id}/diff", response_model=TaskDiffResponse)
def get_task_diff(
    task_id: UUID,
    service: Annotated[TaskService, Depends(get_task_service)],
) -> TaskDiffResponse:
    task = service.get_task(task_id, include_relations=False)
    diff = service.get_task_diff(task_id)
    return TaskDiffResponse(task_id=task.id, status=task.status, diff=diff)


@router.post("/{task_id}/approvals", response_model=list[ApprovalResponse])
def decide_approvals(
    task_id: UUID,
    payload: ApprovalDecisionRequest,
    service: Annotated[TaskService, Depends(get_task_service)],
) -> list[ApprovalResponse]:
    _, approvals = service.decide_approval(
        task_id,
        approved=payload.approved,
        decided_by=payload.decided_by,
        decision_note=payload.decision_note,
    )
    return [ApprovalResponse.model_validate(a) for a in approvals]
