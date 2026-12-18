"""Unit tests for ToolRegistry, WorkspaceFileManager, GitWorkspaceClient, and permissions."""

import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.permissions import PermissionPolicy, is_sensitive_path, requires_human_approval
from app.database.repositories import AuditRepository, ProjectRepository, TaskRepository
from app.exceptions import ApprovalRequiredError, SecurityViolationError
from app.tools.filesystem import WorkspaceFileManager
from app.tools.git import GitWorkspaceClient
from app.tools.registry import ToolRegistry
from app.tools.sandbox_client import DisabledSandboxClient


def test_sensitive_and_approval_path_classification() -> None:
    assert is_sensitive_path(".env")
    assert is_sensitive_path("config/.env.production")
    assert is_sensitive_path("keys/private.pem")
    assert not is_sensitive_path("app/main.py")

    assert requires_human_approval("pyproject.toml", "modify")
    assert requires_human_approval(".github/workflows/ci.yml", "modify")
    assert requires_human_approval("Dockerfile", "modify")
    assert requires_human_approval("app/main.py", "delete")
    assert not requires_human_approval("app/main.py", "modify")


def test_filesystem_write_patch_and_git_diff(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    target = repo / "hello.py"
    target.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    subprocess.run(["git", "add", "hello.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    fs = WorkspaceFileManager(repo)
    diff_write = fs.write_file("hello.py", "def greet():\n    return 'hello'\n")
    assert "-    return 'hi'" in diff_write
    assert "+    return 'hello'" in diff_write

    diff_patch = fs.apply_patch("hello.py", "return 'hello'", "return 'world'")
    assert "+    return 'world'" in diff_patch

    git = GitWorkspaceClient(repo)
    assert "M hello.py" in git.status()
    assert "+    return 'world'" in git.diff()


def test_tool_registry_audits_success_and_denials(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    repo = tmp_path / "proj"
    repo.mkdir()
    (repo / "app.py").write_text("print('ok')\n", encoding="utf-8")

    project = ProjectRepository(db_session).create(name="p1", root_path=str(repo))
    task = TaskRepository(db_session).create(project_id=project.id, title="t1", description="check")
    audit_repo = AuditRepository(db_session)

    registry = ToolRegistry(
        settings=test_settings,
        project_id=project.id,
        task_id=task.id,
        workspace_root=str(repo),
        sandbox_client=DisabledSandboxClient(),
        audit_repo=audit_repo,
    )

    res = registry.execute(
        agent_name="architect", tool_name="read_file", arguments={"path": "app.py"}
    )
    assert res.success is True
    assert "print('ok')" in res.output

    with pytest.raises(SecurityViolationError):
        registry.execute(
            agent_name="architect",
            tool_name="write_file",
            arguments={"path": "app.py", "content": "x"},
        )

    with pytest.raises(ApprovalRequiredError):
        PermissionPolicy.assert_write_authorized(
            "pyproject.toml", action="modify", human_approved=False
        )

    hydrated = TaskRepository(db_session).get_by_id(task.id, include_relations=True)
    assert hydrated is not None
    assert len(hydrated.tool_calls) == 2
    assert hydrated.tool_calls[0].authorized is True
    assert hydrated.tool_calls[1].authorized is False
    assert uuid4() is not None
