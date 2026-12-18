"""Integration tests for Phase 1 API routes, repositories, and migrations."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from typer.testing import CliRunner

from app.cli.main import app as cli_app
from app.database.session import create_db_engine


def test_health_and_readiness(api_client: TestClient) -> None:
    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = api_client.get("/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert body["allow_paid_api"] is False


def test_project_and_task_api_lifecycle(api_client: TestClient, tmp_path: Path) -> None:
    workspace = tmp_path / "sample_repo"
    workspace.mkdir()

    create_proj = api_client.post(
        "/api/v1/projects",
        json={"name": "sample", "root_path": str(workspace), "description": "Sample repo"},
    )
    assert create_proj.status_code == 201
    project_id = create_proj.json()["id"]

    listed = api_client.get("/api/v1/projects")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    create_task = api_client.post(
        "/api/v1/tasks",
        json={"project_id": project_id, "description": "Add health endpoint"},
    )
    assert create_task.status_code == 201
    task_id = create_task.json()["id"]
    assert create_task.json()["status"] == "CREATED"

    fetched = api_client.get(f"/api/v1/tasks/{task_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == task_id

    cancelled = api_client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_alembic_upgrade_creates_all_nine_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite+pysqlite:///{db_file}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    from app.config import Settings

    engine = create_db_engine(Settings(_env_file=None, database_url=db_url))
    tables = set(inspect(engine).get_table_names())
    engine.dispose()

    expected = {
        "projects",
        "tasks",
        "task_steps",
        "agent_runs",
        "messages",
        "tool_calls",
        "approvals",
        "token_usage",
        "memories",
    }
    assert expected.issubset(tables)


def test_cli_help_and_doctor(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "cli.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{db_file}")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    runner = CliRunner()

    res_help = runner.invoke(cli_app, ["--help"])
    assert res_help.exit_code == 0
    assert "DevAgent" in res_help.output

    res_init = runner.invoke(cli_app, ["init"])
    assert res_init.exit_code == 0

    res_doc = runner.invoke(cli_app, ["doctor"])
    assert res_doc.exit_code == 0
    assert "OK" in res_doc.output
