"""Repository for project-scoped Memory persistence and retrieval."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database.models.memory import Memory


class MemoryRepository:
    """Data access layer for structured and semantic project memories."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        project_id: UUID,
        memory_type: str,
        title: str,
        content: str,
        source_task_id: UUID | None = None,
        embedding: list[float] | None = None,
        embedding_model: str | None = None,
    ) -> Memory:
        memory = Memory(
            project_id=project_id,
            memory_type=memory_type,
            title=title,
            content=content,
            source_task_id=source_task_id,
            embedding=embedding,
            embedding_model=embedding_model,
        )
        self.session.add(memory)
        self.session.commit()
        self.session.refresh(memory)
        return memory

    def list_by_project(
        self,
        project_id: UUID,
        *,
        memory_type: str | None = None,
        limit: int = 100,
    ) -> list[Memory]:
        stmt = select(Memory).where(Memory.project_id == project_id)
        if memory_type:
            stmt = stmt.where(Memory.memory_type == memory_type)
        stmt = stmt.order_by(Memory.updated_at.desc()).limit(limit)
        return list(self.session.scalars(stmt).all())

    def search_keyword(
        self,
        project_id: UUID,
        query: str,
        *,
        limit: int = 5,
    ) -> list[Memory]:
        """Fallback keyword retrieval when embeddings are disabled or unavailable."""
        terms = [term.strip().lower() for term in query.split() if len(term.strip()) >= 2]
        candidates = self.list_by_project(project_id, limit=200)
        if not terms:
            return candidates[:limit]

        scored: list[tuple[int, Memory]] = []
        for item in candidates:
            haystack = f"{item.title}\n{item.content}".lower()
            score = sum(haystack.count(term) for term in terms)
            if score > 0:
                scored.append((score, item))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def search_vector(
        self,
        project_id: UUID,
        query_embedding: list[float],
        *,
        limit: int = 5,
    ) -> list[Memory]:
        """Semantic similarity search via pgvector on PostgreSQL, cosine fallback otherwise."""
        dialect_name = self.session.bind.dialect.name if self.session.bind is not None else ""
        if dialect_name == "postgresql":
            stmt = (
                select(Memory)
                .where(Memory.project_id == project_id, Memory.embedding.is_not(None))
                .order_by(Memory.embedding.cosine_distance(query_embedding))
                .limit(limit)
            )
            return list(self.session.scalars(stmt).all())

        # Pure-Python cosine fallback for non-PostgreSQL backends (e.g. SQLite tests)
        candidates = [
            m for m in self.list_by_project(project_id, limit=200) if m.embedding is not None
        ]
        scored = sorted(
            candidates,
            key=lambda m: _cosine_similarity(query_embedding, m.embedding or []),
            reverse=True,
        )
        return scored[:limit]

    def delete_by_id(self, memory_id: UUID) -> bool:
        memory = self.session.get(Memory, memory_id)
        if memory is None:
            return False
        self.session.delete(memory)
        self.session.commit()
        return True

    def delete_by_project(self, project_id: UUID) -> int:
        stmt = delete(Memory).where(Memory.project_id == project_id)
        result = self.session.execute(stmt)
        self.session.commit()
        rowcount = getattr(result, "rowcount", 0)
        return int(rowcount or 0)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return -1.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return -1.0
    return float(dot / (norm_a * norm_b))
