"""Project memory ORM model supporting optional pgvector embeddings."""

from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import get_settings
from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.types import EmbeddingVector


class Memory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Project-scoped knowledge entry for structured and semantic retrieval."""

    __tablename__ = "memories"
    __table_args__ = (
        Index("ix_memories_project_type", "project_id", "memory_type"),
    )

    project_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    memory_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_task_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    embedding: Mapped[list[float] | None] = mapped_column(
        EmbeddingVector(get_settings().embedding_dimensions), nullable=True
    )
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="memories")  # type: ignore[name-defined]  # noqa: F821
