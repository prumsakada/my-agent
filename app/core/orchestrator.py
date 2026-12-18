"""Central DevAgent orchestrator coordinating agents, tools, budgets, and task states."""

import json
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from app.agents.architect import ArchitectOutput
from app.agents.base import AgentContext, AgentOutcome
from app.agents.developer import DeveloperOutput, ProposedFileEdit
from app.agents.manager import ManagerOutput
from app.agents.registry import AgentRegistry
from app.agents.reviewer import ReviewerOutput
from app.agents.security import SecurityOutput
from app.agents.tester import TesterOutput
from app.config import Settings
from app.core.budgets import TaskBudgetGuard
from app.core.permissions import PermissionPolicy, requires_human_approval
from app.core.planner import select_agents_for_request
from app.core.state_machine import TaskState, TaskStateMachine
from app.database.models.task import Task
from app.database.repositories import (
    AuditRepository,
    MemoryRepository,
    ProjectRepository,
    TaskRepository,
)
from app.exceptions import (
    ApprovalRequiredError,
    BudgetExceededError,
    DevAgentError,
    NotFoundError,
    PaidApiBlockedError,
    SecurityViolationError,
)
from app.llm.interfaces import LLMProvider
from app.llm.router import LLMRouter
from app.llm.usage_tracker import UsageTracker
from app.logging import get_logger
from app.memory.retrieval import select_relevant_files
from app.memory.service import MemoryService
from app.tools.filesystem import WorkspaceFileManager
from app.tools.registry import ToolRegistry
from app.tools.sandbox_client import SandboxClient, SandboxRunResult, build_sandbox_client

logger = get_logger(__name__)


class TaskOrchestrator:
    """Executes the DevAgent state machine for a single task with strict backend guards."""

    def __init__(
        self,
        *,
        settings: Settings,
        task_repo: TaskRepository,
        project_repo: ProjectRepository,
        audit_repo: AuditRepository,
        memory_repo: MemoryRepository,
        llm_provider: LLMProvider | None = None,
        sandbox_client: SandboxClient | None = None,
    ) -> None:
        self.settings = settings
        self.task_repo = task_repo
        self.project_repo = project_repo
        self.audit_repo = audit_repo
        self.memory_service = MemoryService(memory_repo, settings)
        self.llm_provider = llm_provider
        self.sandbox_client = sandbox_client or build_sandbox_client(settings)

    def _transition(
        self,
        task: Task,
        target: TaskState,
        *,
        error_message: str | None = None,
        completed: bool = False,
    ) -> Task:
        TaskStateMachine.validate_transition(task.status, target)
        updated = self.task_repo.update_status(
            task.id,
            target.value,
            error_message=error_message,
            completed=completed,
        )
        assert updated is not None
        return updated

    def _record_agent_usage(self, task: Task, outcome: AgentOutcome[Any]) -> None:
        resp = outcome.llm_response
        if resp.cached:
            return
        self.audit_repo.record_token_usage(
            task_id=task.id,
            agent_name=outcome.agent_name,
            provider_name=resp.provider,
            model_name=resp.model,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            estimated_cost_usd=resp.estimated_cost_usd,
            cost_unknown=resp.cost_unknown,
        )
        task.llm_calls_used += 1
        task.total_input_tokens += resp.usage.input_tokens
        task.total_output_tokens += resp.usage.output_tokens
        if resp.cost_unknown:
            task.cost_unknown = True
        elif resp.estimated_cost_usd is not None:
            task.estimated_cost_usd = (task.estimated_cost_usd or 0.0) + resp.estimated_cost_usd
        self.task_repo.save(task)

    def _run_agent(
        self,
        *,
        task: Task,
        registry: AgentRegistry,
        agent_name: str,
        context: AgentContext,
        budget_guard: TaskBudgetGuard,
    ) -> Any:
        budget_guard.check_elapsed()
        agent = registry.get(agent_name)
        model_name = self.settings.model_for_agent(agent_name)
        run_record = self.audit_repo.create_agent_run(
            task_id=task.id,
            agent_name=agent_name,
            model_name=model_name,
            provider_name=agent.router.provider.provider_name,
            input_summary=context.request_description[:400],
        )
        start = time.monotonic()
        try:
            outcome = agent.run(context)
            duration_ms = int((time.monotonic() - start) * 1000)
            self._record_agent_usage(task, outcome)
            self.audit_repo.finish_agent_run(
                run_record.id,
                status="completed",
                output_summary=outcome.llm_response.content[:500],
                duration_ms=duration_ms,
            )
            return outcome.output
        except Exception as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            self.audit_repo.finish_agent_run(
                run_record.id,
                status="failed",
                error_message=str(exc)[:500],
                duration_ms=duration_ms,
            )
            raise

    def run_task(self, task_id: UUID) -> Task:
        """Execute a task from CREATED through the appropriate workflow stages."""
        task = self.task_repo.get_by_id(task_id, include_relations=True)
        if task is None:
            raise NotFoundError(f"Task {task_id} not found.")

        project = self.project_repo.get_by_id(task.project_id)
        if project is None:
            raise NotFoundError(f"Project {task.project_id} not found.")

        tracker = UsageTracker.from_settings(self.settings)
        router = LLMRouter(self.settings, provider=self.llm_provider, tracker=tracker)
        registry = AgentRegistry(self.settings, router)
        budget_guard = TaskBudgetGuard.from_settings(self.settings)
        fs = WorkspaceFileManager(
            project.root_path, max_output_bytes=self.settings.max_tool_output_bytes
        )
        tool_registry = ToolRegistry(
            settings=self.settings,
            project_id=project.id,
            task_id=task.id,
            workspace_root=project.root_path,
            sandbox_client=self.sandbox_client,
            audit_repo=self.audit_repo,
        )

        # Retrieve compact relevant project context (never the entire repo)
        all_files, relevant_files = select_relevant_files(fs, task.description)
        memories = self.memory_service.search(project.id, task.description, limit=4)
        memory_snippets = [f"[{m.memory_type}] {m.title}: {m.content[:300]}" for m in memories]

        plan_selection = select_agents_for_request(task.description)
        task.complexity = plan_selection.complexity
        task.selected_agents = list(plan_selection.selected_agents)
        self.task_repo.save(task)

        try:
            # 1. PLANNING (ManagerAgent)
            task = self._transition(task, TaskState.PLANNING)
            plan_step = self.task_repo.add_step(
                task_id=task.id,
                step_order=1,
                agent_name="manager",
                title="Triage request and plan workflow",
                status="in_progress",
            )
            ctx = AgentContext(
                task_id=str(task.id),
                project_name=project.name,
                request_description=task.description,
                architecture_summary=project.architecture_summary or "",
                relevant_memories=memory_snippets,
                file_tree=all_files,
                relevant_files=relevant_files,
            )
            manager_out: ManagerOutput = self._run_agent(
                task=task,
                registry=registry,
                agent_name="manager",
                context=ctx,
                budget_guard=budget_guard,
            )
            self.task_repo.update_step(
                plan_step.id, status="completed", output_summary=manager_out.understood_goal
            )

            # 2. PLAN_REVIEW (ArchitectAgent)
            task = self._transition(task, TaskState.PLAN_REVIEW)
            arch_step = self.task_repo.add_step(
                task_id=task.id,
                step_order=2,
                agent_name="architect",
                title="Inspect architecture and design plan",
                status="in_progress",
            )
            arch_out: ArchitectOutput = self._run_agent(
                task=task,
                registry=registry,
                agent_name="architect",
                context=ctx,
                budget_guard=budget_guard,
            )
            plan_lines = "\n".join(f"- {s}" for s in arch_out.implementation_plan)
            task.plan_summary = (
                f"{arch_out.architecture_notes}\n\nTarget files: "
                f"{', '.join(arch_out.target_files)}\n\nPlan:\n{plan_lines}"
            )
            self.task_repo.save(task)
            self.task_repo.update_step(
                arch_step.id, status="completed", output_summary=arch_out.architecture_notes[:300]
            )
            ctx.plan_summary = task.plan_summary

            # Refresh relevant files with any target files suggested by Architect
            for target_rel in arch_out.target_files[:4]:
                if target_rel not in ctx.relevant_files:
                    try:
                        ctx.relevant_files[target_rel] = tool_registry.execute(
                            agent_name="architect",
                            tool_name="read_file",
                            arguments={"path": target_rel},
                        ).output
                    except DevAgentError:
                        continue

            # Read-only tasks finish without touching code
            if not plan_selection.requires_code_changes:
                security_notes = ""
                if "security" in task.selected_agents:
                    task = self._transition(task, TaskState.SECURITY_REVIEW)
                    sec_out: SecurityOutput = self._run_agent(
                        task=task,
                        registry=registry,
                        agent_name="security",
                        context=ctx,
                        budget_guard=budget_guard,
                    )
                    security_notes = f"\n\nSecurity review: {sec_out.summary}"
                task.final_report = (
                    f"Goal: {manager_out.understood_goal}\n\n"
                    f"Architecture Analysis:\n{task.plan_summary}{security_notes}"
                )
                self.task_repo.save(task)
                self.memory_service.remember(
                    project_id=project.id,
                    memory_type="summary",
                    title=f"Analysis: {task.title[:100]}",
                    content=arch_out.architecture_notes,
                    source_task_id=task.id,
                )
                return self._transition(task, TaskState.COMPLETED, completed=True)

            # 3. IMPLEMENTING -> TESTING -> SECURITY_REVIEW -> CODE_REVIEW (with revision loop)
            return self._execute_code_workflow(
                task=task,
                project_root=project.root_path,
                project_test_profile=project.default_test_profile,
                registry=registry,
                tool_registry=tool_registry,
                fs=fs,
                ctx=ctx,
                budget_guard=budget_guard,
            )

        except BudgetExceededError as exc:
            logger.warning("task_budget_exceeded", task_id=str(task.id), reason=exc.message)
            return self._transition(
                task,
                TaskState.BUDGET_EXCEEDED,
                error_message=exc.message,
                completed=True,
            )
        except PaidApiBlockedError as exc:
            logger.warning("task_paid_api_blocked", task_id=str(task.id), reason=exc.message)
            return self._transition(
                task,
                TaskState.BLOCKED,
                error_message=exc.message,
            )
        except (SecurityViolationError, ApprovalRequiredError) as exc:
            logger.warning("task_policy_blocked", task_id=str(task.id), reason=exc.message)
            return self._transition(
                task,
                TaskState.BLOCKED,
                error_message=exc.message,
            )
        except Exception as exc:
            logger.exception("task_failed", task_id=str(task.id), error=str(exc))
            return self._transition(
                task,
                TaskState.FAILED,
                error_message=str(exc),
                completed=True,
            )

    def _execute_code_workflow(
        self,
        *,
        task: Task,
        project_root: str,
        project_test_profile: str,
        registry: AgentRegistry,
        tool_registry: ToolRegistry,
        fs: WorkspaceFileManager,
        ctx: AgentContext,
        budget_guard: TaskBudgetGuard,
    ) -> Task:
        step_counter = 3
        while True:
            task = self._transition(task, TaskState.IMPLEMENTING)
            dev_step = self.task_repo.add_step(
                task_id=task.id,
                step_order=step_counter,
                agent_name="developer",
                title=f"Propose implementation (cycle {task.revision_cycles + 1})",
                status="in_progress",
            )
            step_counter += 1

            dev_out: DeveloperOutput = self._run_agent(
                task=task,
                registry=registry,
                agent_name="developer",
                context=ctx,
                budget_guard=budget_guard,
            )

            # Validate every proposed edit and compute unified diff BEFORE modifying disk
            diffs: list[str] = []
            requires_prewrite_approval = False
            gated_paths: list[str] = []
            for edit in dev_out.edits:
                _, safe_rel = fs.resolve_safe_path(edit.path, write=True)
                PermissionPolicy.assert_path_accessible(safe_rel, write=True)
                if requires_human_approval(safe_rel, action=edit.action):
                    requires_prewrite_approval = True
                    gated_paths.append(safe_rel)
                if edit.action == "delete":
                    diffs.append(f"--- a/{safe_rel}\n+++ /dev/null\n@@ delete file {safe_rel} @@\n")
                else:
                    diffs.append(fs.generate_unified_diff(safe_rel, edit.content))

            combined_diff = "\n".join(d for d in diffs if d)
            budget_guard.check_patch_limits(
                changed_files_count=len(dev_out.edits),
                patch_bytes=len(combined_diff.encode("utf-8")),
            )
            task.proposed_diff = combined_diff
            ctx.proposed_diff = combined_diff
            self.task_repo.save(task)
            self.task_repo.update_step(
                dev_step.id, status="completed", output_summary=dev_out.summary[:300]
            )

            # Stage edits in task messages for auditability & deferred/approved application
            staged_payload = [edit.model_dump() for edit in dev_out.edits]
            self.audit_repo.add_message(
                task_id=task.id,
                role="system",
                content="staged_edits",
                metadata_json={
                    "edits": staged_payload,
                    "requires_prewrite_approval": requires_prewrite_approval,
                },
            )

            # If consequential files (dependencies, CI/CD, Docker, deletes) are touched,
            # NEVER write them before explicit human approval!
            if requires_prewrite_approval:
                task = self._transition(task, TaskState.SECURITY_REVIEW)
                sec_out: SecurityOutput = self._run_agent(
                    task=task,
                    registry=registry,
                    agent_name="security",
                    context=ctx,
                    budget_guard=budget_guard,
                )
                task = self._transition(task, TaskState.CODE_REVIEW)
                rev_out: ReviewerOutput = self._run_agent(
                    task=task,
                    registry=registry,
                    agent_name="reviewer",
                    context=ctx,
                    budget_guard=budget_guard,
                )
                self.audit_repo.create_approval(
                    task_id=task.id,
                    action_type="consequential_file_change",
                    description=(
                        f"Approval required before modifying/deleting: {', '.join(gated_paths)}"
                    ),
                    requested_by="developer",
                    diff_snapshot=combined_diff,
                )
                task.final_report = (
                    f"Proposed changes require pre-write human approval for: "
                    f"{', '.join(gated_paths)}\n\n"
                    f"Security review: {sec_out.summary}\n"
                    f"Code review: {rev_out.summary}"
                )
                self.task_repo.save(task)
                return self._transition(task, TaskState.WAITING_FOR_HUMAN_APPROVAL)

            # Apply safe source edits (recording backups so reject can cleanly revert)
            backups = self._snapshot_existing_files(fs, dev_out.edits)
            if backups:
                self.audit_repo.add_message(
                    task_id=task.id,
                    role="system",
                    content="file_backups",
                    metadata_json={"backups": backups},
                )
            self._apply_edits(tool_registry, dev_out.edits, human_approved=False)

            # Refresh git diff if workspace is a git repo
            git_diff_res = tool_registry.execute(
                agent_name="developer", tool_name="git_diff", arguments={}
            )
            if git_diff_res.output and not git_diff_res.output.startswith("("):
                task.proposed_diff = git_diff_res.output
                ctx.proposed_diff = git_diff_res.output
                self.task_repo.save(task)

            # 4. TESTING
            task = self._transition(task, TaskState.TESTING)
            test_step = self.task_repo.add_step(
                task_id=task.id,
                step_order=step_counter,
                agent_name="tester",
                title="Execute sandbox tests and analyze results",
                status="in_progress",
            )
            step_counter += 1

            raw_test_json = tool_registry.execute(
                agent_name="tester",
                tool_name="run_tests",
                arguments={"profile": project_test_profile},
            ).output
            sandbox_res = SandboxRunResult.model_validate(json.loads(raw_test_json))
            ctx.test_output = raw_test_json

            tester_out: TesterOutput = self._run_agent(
                task=task,
                registry=registry,
                agent_name="tester",
                context=ctx,
                budget_guard=budget_guard,
            )
            # Never trust LLM alone: if sandbox actually executed and failed, override passed=False
            actual_passed = tester_out.passed and (not sandbox_res.executed or sandbox_res.passed)
            self.task_repo.update_step(
                test_step.id,
                status="completed" if actual_passed else "failed",
                output_summary=tester_out.summary[:300],
            )

            # 5. SECURITY_REVIEW
            task = self._transition(task, TaskState.SECURITY_REVIEW)
            sec_out = self._run_agent(
                task=task,
                registry=registry,
                agent_name="security",
                context=ctx,
                budget_guard=budget_guard,
            )

            # 6. CODE_REVIEW
            task = self._transition(task, TaskState.CODE_REVIEW)
            rev_out = self._run_agent(
                task=task,
                registry=registry,
                agent_name="reviewer",
                context=ctx,
                budget_guard=budget_guard,
            )

            needs_revision = (
                (sandbox_res.executed and not sandbox_res.passed)
                or not sec_out.approved
                or not rev_out.approved
            )
            if needs_revision:
                # Consume a revision cycle (raises BudgetExceededError if exhausted)
                task.revision_cycles = budget_guard.consume_revision_cycle()
                self.task_repo.save(task)
                ctx.review_feedback = (
                    f"Tests passed={actual_passed}: {tester_out.summary}\n"
                    f"Security approved={sec_out.approved}: {sec_out.summary}\n"
                    f"Review approved={rev_out.approved}: {rev_out.summary} "
                    f"Issues: {', '.join(rev_out.issues)}"
                )
                continue

            # 7. WAITING_FOR_HUMAN_APPROVAL (user reviews diff and runs `devagent task approve`)
            self.audit_repo.create_approval(
                task_id=task.id,
                action_type="accept_changes",
                description=(
                    f"Review diff and approve changes for '{task.title}'. "
                    f"Sandbox executed={sandbox_res.executed}."
                ),
                requested_by="orchestrator",
                diff_snapshot=task.proposed_diff,
            )
            task.final_report = (
                f"Implementation summary: {dev_out.summary}\n\n"
                f"Testing: {tester_out.summary} (sandbox executed={sandbox_res.executed}, "
                f"passed={sandbox_res.passed})\n"
                f"Security Review: {sec_out.summary}\n"
                f"Code Review: {rev_out.summary}"
            )
            self.task_repo.save(task)
            self.memory_service.remember(
                project_id=task.project_id,
                memory_type="decision",
                title=f"Task: {task.title[:100]}",
                content=dev_out.summary,
                source_task_id=task.id,
            )
            return self._transition(task, TaskState.WAITING_FOR_HUMAN_APPROVAL)

    @staticmethod
    def _snapshot_existing_files(
        fs: WorkspaceFileManager, edits: list[ProposedFileEdit]
    ) -> dict[str, str | None]:
        snapshots: dict[str, str | None] = {}
        for edit in edits:
            target, rel = fs.resolve_safe_path(edit.path, write=False)
            if target.exists() and target.is_file():
                snapshots[rel] = target.read_text(encoding="utf-8", errors="replace")
            else:
                snapshots[rel] = None
        return snapshots

    @staticmethod
    def _apply_edits(
        tool_registry: ToolRegistry,
        edits: list[ProposedFileEdit],
        *,
        human_approved: bool,
    ) -> None:
        for edit in edits:
            if edit.action == "delete":
                if not human_approved:
                    raise ApprovalRequiredError(
                        f"Deleting '{edit.path}' requires explicit human approval."
                    )
                target, _ = tool_registry.fs.resolve_safe_path(edit.path, write=True)
                if target.exists():
                    target.unlink()
                continue
            tool_registry.execute(
                agent_name="developer",
                tool_name="write_file",
                arguments={
                    "path": edit.path,
                    "content": edit.content,
                    "human_approved": human_approved,
                },
            )

    @staticmethod
    def apply_or_revert_on_approval(
        *,
        workspace_root: str,
        messages: list[Any],
        approved: bool,
    ) -> None:
        """Apply deferred gated edits upon approval or revert non-gated edits upon rejection."""
        fs = WorkspaceFileManager(workspace_root)
        staged_edits: list[ProposedFileEdit] = []
        requires_prewrite = False
        backups: dict[str, str | None] = {}

        for msg in messages:
            if msg.content == "staged_edits" and isinstance(msg.metadata_json, dict):
                raw_edits = msg.metadata_json.get("edits", [])
                staged_edits = [ProposedFileEdit.model_validate(e) for e in raw_edits]
                requires_prewrite = bool(msg.metadata_json.get("requires_prewrite_approval", False))
            elif msg.content == "file_backups" and isinstance(msg.metadata_json, dict):
                raw_backups = msg.metadata_json.get("backups", {})
                if isinstance(raw_backups, dict):
                    backups = raw_backups

        if approved and requires_prewrite and staged_edits:
            for edit in staged_edits:
                target, _ = fs.resolve_safe_path(edit.path, write=True)
                if edit.action == "delete":
                    if target.exists():
                        target.unlink()
                else:
                    fs.write_file(edit.path, edit.content, human_approved=True)
        elif not approved and backups:
            for rel_path, original in backups.items():
                target = Path(workspace_root).resolve() / rel_path
                if original is None:
                    if target.exists():
                        target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(original, encoding="utf-8")
