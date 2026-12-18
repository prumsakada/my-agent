"""Service layer for managing registered project workspaces."""

from pathlib import Path
from uuid import UUID

from app.database.models.project import Project
from app.database.repositories.project_repo import ProjectRepository
from app.exceptions import ConfigurationError, NotFoundError


class ProjectService:
    """Business logic for project registration and lookup."""

    def __init__(self, repo: ProjectRepository) -> None:
        self.repo = repo

    def register_project(
        self,
        *,
        root_path: str,
        name: str | None = None,
        description: str | None = None,
        default_test_profile: str = "pytest",
    ) -> Project:
        """Validate a workspace directory and register it in PostgreSQL."""
        resolved = Path(root_path).expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise ConfigurationError(
                f"Project path does not exist or is not a directory: {resolved}"
            )

        existing_by_path = self.repo.get_by_root_path(str(resolved))
        if existing_by_path is not None:
            return existing_by_path

        project_name = (name or resolved.name).strip()
        if not project_name:
            raise ConfigurationError("Project name cannot be empty.")

        if self.repo.get_by_name(project_name) is not None:
            raise ConfigurationError(f"A project named '{project_name}' is already registered.")

        return self.repo.create(
            name=project_name,
            root_path=str(resolved),
            description=description,
            default_test_profile=default_test_profile,
        )

    def get_project(self, project_id: UUID) -> Project:
        project = self.repo.get_by_id(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")
        return project

    def list_projects(self) -> list[Project]:
        return self.repo.list_all()
