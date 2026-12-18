"""Validated, permission-checked, and audited tool registry."""

import time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.config import Settings
from app.core.permissions import PermissionPolicy
from app.database.repositories.audit_repo import AuditRepository
from app.exceptions import DevAgentError, SecurityViolationError
from app.tools.filesystem import WorkspaceFileManager
from app.tools.git import GitWorkspaceClient
from app.tools.sandbox_client import SandboxClient


class ListFilesInput(BaseModel):
    subdir: str = "."
    max_entries: int = Field(default=200, ge=1, le=500)


class ReadFileInput(BaseModel):
    path: str = Field(min_length=1, max_length=512)


class WriteFileInput(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    content: str
    human_approved: bool = False


class ApplyPatchInput(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    old_snippet: str = Field(min_length=1)
    new_snippet: str
    human_approved: bool = False


class GitStatusInput(BaseModel):
    pass


class GitDiffInput(BaseModel):
    path: str | None = None


class RunTestsInput(BaseModel):
    profile: str = "pytest"


class RunLinterInput(BaseModel):
    profile: str = "ruff"


class ToolExecutionResult(BaseModel):
    """Normalized result returned from ToolRegistry.execute."""

    tool_name: str
    success: bool
    output: str
    truncated: bool = False


class ToolRegistry:
    """Central registry validating, authorizing, executing, and auditing tool calls."""

    def __init__(
        self,
        *,
        settings: Settings,
        project_id: UUID,
        task_id: UUID,
        workspace_root: str,
        sandbox_client: SandboxClient,
        audit_repo: AuditRepository | None = None,
    ) -> None:
        self.settings = settings
        self.project_id = project_id
        self.task_id = task_id
        self.workspace_root = workspace_root
        self.fs = WorkspaceFileManager(
            workspace_root, max_output_bytes=settings.max_tool_output_bytes
        )
        self.git = GitWorkspaceClient(
            workspace_root, max_output_bytes=settings.max_tool_output_bytes
        )
        self.sandbox = sandbox_client
        self.audit_repo = audit_repo

    def _truncate(self, text: str) -> tuple[str, bool]:
        limit = self.settings.max_tool_output_bytes
        encoded = text.encode("utf-8")
        if len(encoded) <= limit:
            return text, False
        clipped = encoded[:limit].decode("utf-8", errors="replace")
        return clipped + f"\n...[TRUNCATED at {limit} bytes]", True

    def execute(
        self,
        *,
        agent_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Validate, authorize, execute, truncate, and audit a single tool call."""
        args = arguments or {}
        start = time.monotonic()

        try:
            PermissionPolicy.assert_tool_allowed(agent_name, tool_name)
            raw_output = self._dispatch(tool_name, args)
            output, truncated = self._truncate(raw_output)
            duration_ms = int((time.monotonic() - start) * 1000)

            if self.audit_repo is not None:
                self.audit_repo.record_tool_call(
                    task_id=self.task_id,
                    agent_name=agent_name,
                    tool_name=tool_name,
                    arguments_json=self._redact_args(args),
                    status="succeeded",
                    authorized=True,
                    output_summary=output[:500],
                    output_bytes=len(output.encode("utf-8")),
                    duration_ms=duration_ms,
                )
            return ToolExecutionResult(
                tool_name=tool_name,
                success=True,
                output=output,
                truncated=truncated,
            )
        except DevAgentError as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            authorized = not isinstance(exc, SecurityViolationError)
            if self.audit_repo is not None:
                self.audit_repo.record_tool_call(
                    task_id=self.task_id,
                    agent_name=agent_name,
                    tool_name=tool_name,
                    arguments_json=self._redact_args(args),
                    status="denied" if not authorized else "failed",
                    authorized=authorized,
                    error_message=exc.message,
                    duration_ms=duration_ms,
                )
            raise

    @staticmethod
    def _redact_args(args: dict[str, Any]) -> dict[str, Any]:
        """Avoid storing huge file bodies in tool audit logs."""
        sanitized: dict[str, Any] = {}
        for k, v in args.items():
            if k in {"content", "new_snippet", "old_snippet"} and isinstance(v, str):
                sanitized[k] = f"<{len(v)} chars>"
            else:
                sanitized[k] = v
        return sanitized

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> str:
        if tool_name == "list_files":
            inp = ListFilesInput.model_validate(args)
            return "\n".join(self.fs.list_files(inp.subdir, max_entries=inp.max_entries))

        if tool_name == "read_file":
            inp_r = ReadFileInput.model_validate(args)
            return self.fs.read_file(inp_r.path)

        if tool_name == "write_file":
            inp_w = WriteFileInput.model_validate(args)
            return self.fs.write_file(
                inp_w.path, inp_w.content, human_approved=inp_w.human_approved
            )

        if tool_name == "apply_patch":
            inp_p = ApplyPatchInput.model_validate(args)
            return self.fs.apply_patch(
                inp_p.path,
                inp_p.old_snippet,
                inp_p.new_snippet,
                human_approved=inp_p.human_approved,
            )

        if tool_name == "git_status":
            GitStatusInput.model_validate(args)
            return self.git.status()

        if tool_name == "git_diff":
            inp_d = GitDiffInput.model_validate(args)
            return self.git.diff(inp_d.path)

        if tool_name == "run_tests":
            inp_t = RunTestsInput.model_validate(args)
            res = self.sandbox.run_profile(
                project_id=str(self.project_id),
                workspace_path=self.workspace_root,
                profile=inp_t.profile,
            )
            return res.model_dump_json()

        if tool_name == "run_linter":
            inp_l = RunLinterInput.model_validate(args)
            res = self.sandbox.run_profile(
                project_id=str(self.project_id),
                workspace_path=self.workspace_root,
                profile=inp_l.profile,
            )
            return res.model_dump_json()

        raise SecurityViolationError(f"Unknown tool: {tool_name}")
