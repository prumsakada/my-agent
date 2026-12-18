"""High-level project memory service with semantic search and keyword fallback."""

from uuid import UUID

from app.config import Settings
from app.database.models.memory import Memory
from app.database.repositories.memory_repo import MemoryRepository
from app.llm.interfaces import sanitize_text_for_llm
from app.logging import get_logger
from app.memory.embeddings import EmbeddingProvider, build_embedding_provider

logger = get_logger(__name__)


class MemoryService:
    """Manages project-scoped memories safely (no secrets, embedding optional)."""

    def __init__(
        self,
        repo: MemoryRepository,
        settings: Settings,
        *,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.repo = repo
        self.settings = settings
        self.embedding_provider = (
            embedding_provider
            if embedding_provider is not None
            else build_embedding_provider(settings)
        )

    def remember(
        self,
        *,
        project_id: UUID,
        memory_type: str,
        title: str,
        content: str,
        source_task_id: UUID | None = None,
    ) -> Memory:
        """Store a sanitized memory item, generating an embedding only if configured."""
        clean_title = sanitize_text_for_llm(title)[:290]
        clean_content = sanitize_text_for_llm(content)[:4000]

        vector: list[float] | None = None
        model_name: str | None = None
        if self.embedding_provider is not None:
            try:
                vector = self.embedding_provider.embed(f"{clean_title}\n{clean_content}")
                model_name = self.embedding_provider.model_name
            except Exception as exc:
                # Degrade gracefully to keyword-searchable memory if embedding service fails
                logger.warning("memory_embedding_unavailable", error=str(exc))

        return self.repo.create(
            project_id=project_id,
            memory_type=memory_type,
            title=clean_title,
            content=clean_content,
            source_task_id=source_task_id,
            embedding=vector,
            embedding_model=model_name,
        )

    def search(self, project_id: UUID, query: str, *, limit: int = 5) -> list[Memory]:
        """Retrieve relevant memories via vector similarity or keyword fallback."""
        if self.embedding_provider is not None:
            try:
                q_vec = self.embedding_provider.embed(query)
                vec_results = self.repo.search_vector(project_id, q_vec, limit=limit)
                if vec_results:
                    return vec_results
            except Exception as exc:
                logger.warning("memory_vector_search_fallback", error=str(exc))

        return self.repo.search_keyword(project_id, query, limit=limit)

    def delete_memory(self, memory_id: UUID) -> bool:
        return self.repo.delete_by_id(memory_id)

    def clear_project_memory(self, project_id: UUID) -> int:
        return self.repo.delete_by_project(project_id)
