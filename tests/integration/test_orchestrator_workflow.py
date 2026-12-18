"""Integration tests for full multi-agent orchestrator workflows and approvals."""

import json
import subprocess
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.core.orchestrator import TaskOrchestrator
from app.core.state_machine import TaskState
from app.database.repositories import (
    AuditRepository,
    MemoryRepository,
    ProjectRepository,
    TaskRepository,
)
from app.llm.interfaces import LLMRequest
from app.llm.mock import MockLLMProvider
from app.services.task_service import TaskService
from app.tools.sandbox_client import SandboxClient, SandboxRunResult


class _PassingSandbox(SandboxClient):
    def __init__(self) -> None:
        self.calls = 0

    def run_profile(
        self,
        *,
        project_id: str,
        workspace_path: str,
        profile: str,
        timeout_seconds: int | None = None,
    ) -> SandboxRunResult:
        self.calls += 1
        return SandboxRunResult(
            executed=True,
            passed=True,
            exit_code=0,
            profile=profile,
            stdout="1 passed in 0.05s",
            stderr="",
            duration_ms=50,
        )


def _workflow_mock_responder(
    *,
    target_path: str = "calc.py",
    new_content: str = "def add(a: int, b: int) -> int:\n    return a + b\n",
    action: str = "modify",
):
    def _respond(req: LLMRequest) -> str:
        sys_prompt = req.messages[0].content.lower()
        if "manager agent" in sys_prompt:
            return json.dumps(
                {
                    "understood_goal": "Implement add helper",
                    "missing_requirements": [],
                    "recommended_agents": [
                        "manager",
                        "architect",
                        "developer",
                        "tester",
                        "security",
                        "reviewer",
                    ],
                    "steps": ["Inspect", "Implement", "Test", "Review"],
                }
            )
        if "architect agent" in sys_prompt:
            return json.dumps(
                {
                    "architecture_notes": "Small Python module",
                    "target_files": [target_path],
                    "implementation_plan": [f"Update {target_path}"],
                    "risks_and_side_effects": [],
                }
            )
        if "developer agent" in sys_prompt:
            return json.dumps(
                {
                    "summary": f"Updated {target_path}",
                    "edits": [
                        {
                            "path": target_path,
                            "action": action,
                            "content": new_content,
                            "rationale": "Implement requested behavior",
                        }
                    ],
                }
            )
        if "tester agent" in sys_prompt:
            return json.dumps(
                {
                    "passed": True,
                    "summary": "Sandbox pytest passed (1 passed).",
                    "failing_tests": [],
                    "recommended_fixes": [],
                }
            )
        if "security agent" in sys_prompt:
            return json.dumps(
                {
                    "approved": True,
                    "summary": "No security issues found.",
                    "findings": [],
                }
            )
        return json.dumps(
            {
                "approved": True,
                "summary": "Clean implementation.",
                "issues": [],
                "suggestions": [],
            }
        )

    return _respond


def test_full_code_workflow_with_sandbox_diff_and_human_approval(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    repo = tmp_path / "calc_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo, check=True)
    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return 0\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "calc.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)

    project = ProjectRepository(db_session).create(name="calc", root_path=str(repo))
    task_repo = TaskRepository(db_session)
    audit_repo = AuditRepository(db_session)
    task = task_repo.create(
        project_id=project.id,
        title="Fix add function",
        description="Update calc.py so add returns a + b",
    )

    sandbox = _PassingSandbox()
    orchestrator = TaskOrchestrator(
        settings=test_settings,
        task_repo=task_repo,
        project_repo=ProjectRepository(db_session),
        audit_repo=audit_repo,
        memory_repo=MemoryRepository(db_session),
        llm_provider=MockLLMProvider(responder=_workflow_mock_responder()),
        sandbox_client=sandbox,
    )
    finished = orchestrator.run_task(task.id)
    assert finished.status == TaskState.WAITING_FOR_HUMAN_APPROVAL.value
    assert sandbox.calls == 1
    assert "+    return a + b" in (finished.proposed_diff or "")
    assert finished.llm_calls_used == 6
    assert len(finished.agent_runs) == 6
    assert len(finished.token_usages) == 6

    service = TaskService(task_repo, ProjectRepository(db_session), audit_repo)
    approved_task, approvals = service.decide_approval(
        finished.id, approved=True, decided_by="owner"
    )
    assert approved_task.status == TaskState.COMPLETED.value
    assert approvals[0].status == "approved"
    assert "return a + b" in (repo / "calc.py").read_text(encoding="utf-8")


def test_rejection_reverts_workspace_changes(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    repo = tmp_path / "revert_repo"
    repo.mkdir()
    (repo / "calc.py").write_text("ORIGINAL = 1\n", encoding="utf-8")

    project = ProjectRepository(db_session).create(name="rev", root_path=str(repo))
    task_repo = TaskRepository(db_session)
    audit_repo = AuditRepository(db_session)
    task = task_repo.create(
        project_id=project.id,
        title="Modify calc",
        description="Update calc.py value to 2",
    )

    orchestrator = TaskOrchestrator(
        settings=test_settings,
        task_repo=task_repo,
        project_repo=ProjectRepository(db_session),
        audit_repo=audit_repo,
        memory_repo=MemoryRepository(db_session),
        llm_provider=MockLLMProvider(
            responder=_workflow_mock_responder(target_path="calc.py", new_content="ORIGINAL = 2\n")
        ),
        sandbox_client=_PassingSandbox(),
    )
    waiting = orchestrator.run_task(task.id)
    assert waiting.status == TaskState.WAITING_FOR_HUMAN_APPROVAL.value

    service = TaskService(task_repo, ProjectRepository(db_session), audit_repo)
    cancelled_task, _ = service.decide_approval(waiting.id, approved=False, decision_note="No")
    assert cancelled_task.status == TaskState.CANCELLED.value
    assert (repo / "calc.py").read_text(encoding="utf-8") == "ORIGINAL = 1\n"


def test_consequential_file_requires_approval_before_writing(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    repo = tmp_path / "deps_repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    project = ProjectRepository(db_session).create(name="deps", root_path=str(repo))
    task_repo = TaskRepository(db_session)
    audit_repo = AuditRepository(db_session)
    task = task_repo.create(
        project_id=project.id,
        title="Add dependency",
        description="Update pyproject.toml dependencies",
    )

    orchestrator = TaskOrchestrator(
        settings=test_settings,
        task_repo=task_repo,
        project_repo=ProjectRepository(db_session),
        audit_repo=audit_repo,
        memory_repo=MemoryRepository(db_session),
        llm_provider=MockLLMProvider(
            responder=_workflow_mock_responder(
                target_path="pyproject.toml",
                new_content="[project]\nname='x'\ndependencies=['httpx']\n",
            )
        ),
    )
    waiting = orchestrator.run_task(task.id)
    assert waiting.status == TaskState.WAITING_FOR_HUMAN_APPROVAL.value
    # File on disk MUST NOT be modified before human approves!
    assert "httpx" not in (repo / "pyproject.toml").read_text(encoding="utf-8")

    service = TaskService(task_repo, ProjectRepository(db_session), audit_repo)
    completed, _ = service.decide_approval(waiting.id, approved=True)
    assert completed.status == TaskState.COMPLETED.value
    assert "httpx" in (repo / "pyproject.toml").read_text(encoding="utf-8")


def test_budget_exhaustion_stops_task_safely(
    db_session: Session, test_settings: Settings, tmp_path: Path
) -> None:
    repo = tmp_path / "budget_repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    tight_settings = test_settings.model_copy(update={"max_llm_calls_per_task": 2})
    project = ProjectRepository(db_session).create(name="b1", root_path=str(repo))
    task_repo = TaskRepository(db_session)
    task = task_repo.create(
        project_id=project.id,
        title="Feature",
        description="Implement new API endpoint in app.py",
    )
    orchestrator = TaskOrchestrator(
        settings=tight_settings,
        task_repo=task_repo,
        project_repo=ProjectRepository(db_session),
        audit_repo=AuditRepository(db_session),
        memory_repo=MemoryRepository(db_session),
        llm_provider=MockLLMProvider(responder=_workflow_mock_responder()),
    )
    stopped = orchestrator.run_task(task.id)
    assert stopped.status == TaskState.BUDGET_EXCEEDED.value
    assert "Maximum LLM calls" in (stopped.error_message or "")


def test_recover_interrupted_tasks_marks_running_tasks_blocked(
    db_session: Session, tmp_path: Path
) -> None:
    repo = tmp_path / "rec"
    repo.mkdir()
    project = ProjectRepository(db_session).create(name="rec", root_path=str(repo))
    task_repo = TaskRepository(db_session)
    task = task_repo.create(project_id=project.id, title="Mid-run", description="Test recovery")
    task_repo.update_status(task.id, TaskState.IMPLEMENTING.value)

    service = TaskService(task_repo, ProjectRepository(db_session), AuditRepository(db_session))
    recovered = service.recover_interrupted_tasks()
    assert len(recovered) == 1
    assert recovered[0].status == TaskState.BLOCKED.value
