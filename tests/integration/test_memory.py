"""Integration tests for project memory with embeddings and keyword fallback."""

from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.database.repositories import MemoryRepository, ProjectRepository
from app.memory.embeddings import DeterministicMockEmbeddingProvider
from app.memory.service import MemoryService


def test_memory_keyword_fallback_and_project_isolation(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    p1_dir = tmp_path / "p1"
    p2_dir = tmp_path / "p2"
    p1_dir.mkdir()
    p2_dir.mkdir()

    proj_repo = ProjectRepository(db_session)
    p1 = proj_repo.create(name="proj1", root_path=str(p1_dir))
    p2 = proj_repo.create(name="proj2", root_path=str(p2_dir))

    service = MemoryService(MemoryRepository(db_session), test_settings)
    m1 = service.remember(
        project_id=p1.id,
        memory_type="architecture",
        title="Authentication Architecture",
        content="Bearer token checked in app/api/deps.py; SECRET_KEY=never_stored",
    )
    service.remember(
        project_id=p2.id,
        memory_type="architecture",
        title="Other Project Auth",
        content="Authentication uses OAuth2 in project 2",
    )

    assert "never_stored" not in m1.content
    assert "[REDACTED]" in m1.content

    results = service.search(p1.id, "authentication architecture", limit=5)
    assert len(results) == 1
    assert results[0].project_id == p1.id

    deleted_count = service.clear_project_memory(p1.id)
    assert deleted_count == 1
    assert service.search(p1.id, "authentication", limit=5) == []
    assert len(service.search(p2.id, "authentication", limit=5)) == 1


def test_memory_vector_search_when_embeddings_configured(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    p_dir = tmp_path / "pvec"
    p_dir.mkdir()
    project = ProjectRepository(db_session).create(name="pvec", root_path=str(p_dir))

    cfg = test_settings.model_copy(
        update={"embedding_provider": "mock", "embedding_dimensions": 64}
    )
    embedder = DeterministicMockEmbeddingProvider(dimensions=64)
    service = MemoryService(MemoryRepository(db_session), cfg, embedding_provider=embedder)

    service.remember(
        project_id=project.id,
        memory_type="decision",
        title="Use PostgreSQL with pgvector",
        content="Vector similarity search for project memories.",
    )
    service.remember(
        project_id=project.id,
        memory_type="note",
        title="CLI uses Typer",
        content="Typer renders Rich tables.",
    )

    results = service.search(project.id, "Use PostgreSQL with pgvector", limit=2)
    assert len(results) == 2
    assert results[0].title == "Use PostgreSQL with pgvector"
    assert results[0].embedding_model == "mock-embed"
