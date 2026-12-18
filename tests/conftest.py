"""Shared pytest fixtures for DevAgent tests."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, clear_settings_cache
from app.database.session import create_db_engine, create_session_factory, init_db_schema
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_settings_cache() -> Generator[None, None, None]:
    clear_settings_cache()
    yield
    clear_settings_cache()


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_devagent.db"
    return Settings(
        app_env="test",
        database_url=f"sqlite+pysqlite:///{db_file}",
        llm_provider="mock",
        llm_model="mock-local",
        allow_paid_api=False,
        max_api_budget_usd=0.0,
        sandbox_mode="disabled",
    )


@pytest.fixture()
def db_engine(test_settings: Settings) -> Generator[Engine, None, None]:
    engine = create_db_engine(test_settings)
    init_db_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    factory: sessionmaker[Session] = create_session_factory(db_engine)
    with factory() as session:
        yield session


@pytest.fixture()
def api_client(test_settings: Settings, db_engine: Engine) -> Generator[TestClient, None, None]:
    app = create_app(test_settings, engine=db_engine, auto_init_schema=False)
    with TestClient(app) as client:
        yield client
