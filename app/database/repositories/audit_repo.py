"""Repository for AgentRun, Message, ToolCall, Approval, and TokenUsage records."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.base import utc_now
from app.database.models.audit import AgentRun, Approval, Message, TokenUsage, ToolCall


class AuditRepository:
    """Data access layer for orchestration audit, approval, and usage records."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_agent_run(
        self,
        *,
        task_id: UUID,
        agent_name: str,
        model_name: str,
        provider_name: str,
        input_summary: str | None = None,
    ) -> AgentRun:
        run = AgentRun(
            task_id=task_id,
            agent_name=agent_name,
            model_name=model_name,
            provider_name=provider_name,
            status="running",
            input_summary=input_summary,
        )
        self.session.add(run)
        self.session.commit()
        self.session.refresh(run)
        return run

    def finish_agent_run(
        self,
        run_id: UUID,
        *,
        status: str,
        output_summary: str | None = None,
        error_message: str | None = None,
        duration_ms: int | None = None,
    ) -> AgentRun | None:
        run = self.session.get(AgentRun, run_id)
        if run is None:
            return None
        run.status = status
        run.output_summary = output_summary
        run.error_message = error_message
        run.duration_ms = duration_ms
        run.finished_at = utc_now()
        self.session.commit()
        self.session.refresh(run)
        return run

    def add_message(
        self,
        *,
        task_id: UUID,
        role: str,
        content: str,
        agent_run_id: UUID | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Message:
        msg = Message(
            task_id=task_id,
            agent_run_id=agent_run_id,
            role=role,
            content=content,
            metadata_json=metadata_json or {},
        )
        self.session.add(msg)
        self.session.commit()
        self.session.refresh(msg)
        return msg

    def record_tool_call(
        self,
        *,
        task_id: UUID,
        agent_name: str,
        tool_name: str,
        arguments_json: dict[str, Any],
        status: str,
        authorized: bool,
        output_summary: str | None = None,
        output_bytes: int = 0,
        duration_ms: int | None = None,
        error_message: str | None = None,
    ) -> ToolCall:
        record = ToolCall(
            task_id=task_id,
            agent_name=agent_name,
            tool_name=tool_name,
            arguments_json=arguments_json,
            status=status,
            authorized=authorized,
            output_summary=output_summary,
            output_bytes=output_bytes,
            duration_ms=duration_ms,
            error_message=error_message,
        )
        self.session.add(record)
        self.session.commit()
        self.session.refresh(record)
        return record

    def create_approval(
        self,
        *,
        task_id: UUID,
        action_type: str,
        description: str,
        requested_by: str,
        diff_snapshot: str | None = None,
    ) -> Approval:
        approval = Approval(
            task_id=task_id,
            action_type=action_type,
            description=description,
            status="pending",
            requested_by=requested_by,
            diff_snapshot=diff_snapshot,
        )
        self.session.add(approval)
        self.session.commit()
        self.session.refresh(approval)
        return approval

    def get_pending_approvals(self, task_id: UUID) -> list[Approval]:
        stmt = (
            select(Approval)
            .where(Approval.task_id == task_id, Approval.status == "pending")
            .order_by(Approval.created_at.asc())
        )
        return list(self.session.scalars(stmt).all())

    def decide_approval(
        self,
        approval_id: UUID,
        *,
        approved: bool,
        decided_by: str = "cli_user",
        decision_note: str | None = None,
    ) -> Approval | None:
        approval = self.session.get(Approval, approval_id)
        if approval is None:
            return None
        approval.status = "approved" if approved else "rejected"
        approval.decided_by = decided_by
        approval.decision_note = decision_note
        approval.decided_at = utc_now()
        self.session.commit()
        self.session.refresh(approval)
        return approval

    def record_token_usage(
        self,
        *,
        task_id: UUID,
        agent_name: str,
        provider_name: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float | None,
        cost_unknown: bool,
    ) -> TokenUsage:
        usage = TokenUsage(
            task_id=task_id,
            agent_name=agent_name,
            provider_name=provider_name,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            estimated_cost_usd=estimated_cost_usd,
            cost_unknown=cost_unknown,
        )
        self.session.add(usage)
        self.session.commit()
        self.session.refresh(usage)
        return usage

    def list_token_usage_for_task(self, task_id: UUID) -> list[TokenUsage]:
        stmt = (
            select(TokenUsage)
            .where(TokenUsage.task_id == task_id)
            .order_by(TokenUsage.created_at.asc())
        )
        return list(self.session.scalars(stmt).all())
