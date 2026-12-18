"""ORM models for DevAgent."""

from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Project(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Registered software project workspace managed by DevAgent."""

    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    root_path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    architecture_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_test_profile: Mapped[str] = mapped_column(String(64), default="pytest", nullable=False)
    last_indexed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    tasks: Mapped[list["Task"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
    memories: Mapped[list["Memory"]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="project", cascade="all, delete-orphan"
    )
