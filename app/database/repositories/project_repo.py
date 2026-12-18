"""Repository for Project persistence."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.base import utc_now
from app.database.models.project import Project


class ProjectRepository:
    """Data access layer for Project records."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        name: str,
        root_path: str,
        description: str | None = None,
        default_test_profile: str = "pytest",
    ) -> Project:
        project = Project(
            name=name,
            root_path=root_path,
            description=description,
            default_test_profile=default_test_profile,
        )
        self.session.add(project)
        self.session.commit()
        self.session.refresh(project)
        return project

    def get_by_id(self, project_id: UUID) -> Project | None:
        return self.session.get(Project, project_id)

    def get_by_name(self, name: str) -> Project | None:
        stmt = select(Project).where(Project.name == name)
        return self.session.scalar(stmt)

    def get_by_root_path(self, root_path: str) -> Project | None:
        stmt = select(Project).where(Project.root_path == root_path)
        return self.session.scalar(stmt)

    def list_all(self) -> list[Project]:
        stmt = select(Project).order_by(Project.created_at.desc())
        return list(self.session.scalars(stmt).all())

    def update_architecture_summary(self, project_id: UUID, summary: str) -> Project | None:
        project = self.get_by_id(project_id)
        if project is None:
            return None
        project.architecture_summary = summary
        project.last_indexed_at = utc_now()
        self.session.commit()
        self.session.refresh(project)
        return project
