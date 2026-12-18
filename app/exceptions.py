"""Domain exceptions for DevAgent."""

from typing import Any


class DevAgentError(Exception):
    """Base exception for all DevAgent domain errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "devagent_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}


class ConfigurationError(DevAgentError):
    """Raised when configuration or environment settings are invalid."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="configuration_error", details=details)


class PaidApiBlockedError(DevAgentError):
    """Raised when a paid LLM API is requested while local-only mode is active."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="paid_api_blocked", details=details)


class BudgetExceededError(DevAgentError):
    """Raised when a task or session exceeds configured token, call, time, or USD limits."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="budget_exceeded", details=details)


class SecurityViolationError(DevAgentError):
    """Raised when a filesystem, git, tool, or sandbox security policy is violated."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="security_violation", details=details)


class InvalidStateTransitionError(DevAgentError):
    """Raised when an invalid task workflow state transition is attempted."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="invalid_state_transition", details=details)


class ApprovalRequiredError(DevAgentError):
    """Raised when a consequential operation requires explicit human approval."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="approval_required", details=details)


class NotFoundError(DevAgentError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="not_found", details=details)


class ProviderError(DevAgentError):
    """Normalized error from an LLM or embedding provider."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        merged_details = {"provider": provider, "retryable": retryable, **(details or {})}
        super().__init__(message, code="provider_error", details=merged_details)
        self.provider = provider
        self.retryable = retryable


class SandboxError(DevAgentError):
    """Raised when isolated sandbox execution fails or violates policy."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="sandbox_error", details=details)
