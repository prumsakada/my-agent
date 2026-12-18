"""Project registration and listing API routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import get_project_service, require_api_auth
from app.schemas import ProjectCreateRequest, ProjectResponse
from app.services.project_service import ProjectService

router = APIRouter(
    prefix="/api/v1/projects",
    tags=["projects"],
    dependencies=[Depends(require_api_auth)],
)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> ProjectResponse:
    project = service.register_project(
        name=payload.name,
        root_path=payload.root_path,
        description=payload.description,
        default_test_profile=payload.default_test_profile,
    )
    return ProjectResponse.model_validate(project)


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> list[ProjectResponse]:
    return [ProjectResponse.model_validate(p) for p in service.list_projects()]
