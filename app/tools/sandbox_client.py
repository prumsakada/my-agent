"""Isolated sandbox runner client for executing approved test and linter profiles."""

import hmac
from abc import ABC, abstractmethod
from typing import Literal, cast

import httpx
from pydantic import BaseModel, Field

from app.config import Settings
from app.exceptions import SandboxError, SecurityViolationError

ApprovedProfile = Literal["pytest", "ruff", "mypy"]

APPROVED_TEST_PROFILES: dict[str, list[str]] = {
    "pytest": ["pytest", "-q"],
    "ruff": ["ruff", "check", "."],
    "mypy": ["mypy", "app"],
}


class SandboxRunRequest(BaseModel):
    """Job payload submitted to the isolated sandbox runner."""

    project_id: str
    workspace_path: str
    profile: ApprovedProfile
    timeout_seconds: int = Field(default=120, ge=5, le=900)


class SandboxRunResult(BaseModel):
    """Normalized execution evidence returned by the sandbox runner."""

    executed: bool
    passed: bool
    exit_code: int
    profile: str
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    note: str = ""


class SandboxClient(ABC):
    """Abstract client for executing approved verification profiles."""

    @abstractmethod
    def run_profile(
        self,
        *,
        project_id: str,
        workspace_path: str,
        profile: str,
        timeout_seconds: int | None = None,
    ) -> SandboxRunResult:
        """Run an approved verification profile in an isolated environment."""


class DisabledSandboxClient(SandboxClient):
    """Safe default when no isolated sandbox runner is configured."""

    def run_profile(
        self,
        *,
        project_id: str,
        workspace_path: str,
        profile: str,
        timeout_seconds: int | None = None,
    ) -> SandboxRunResult:
        if profile not in APPROVED_TEST_PROFILES:
            raise SecurityViolationError(
                f"Test/linter profile '{profile}' is not in approved profiles."
            )
        return SandboxRunResult(
            executed=False,
            passed=False,
            exit_code=-1,
            profile=profile,
            note=(
                "Sandbox runner is disabled (SANDBOX_MODE=disabled). "
                "Untrusted project code is never executed inside the API container."
            ),
        )


class HttpSandboxClient(SandboxClient):
    """Authenticated HTTP client communicating with the isolated sandbox runner service."""

    def __init__(self, settings: Settings, *, client: httpx.Client | None = None) -> None:
        self.settings = settings
        if settings.sandbox_shared_token is None:
            raise SandboxError("SANDBOX_SHARED_TOKEN is required for remote sandbox mode.")
        self._token = settings.sandbox_shared_token.get_secret_value()
        self._base_url = settings.sandbox_runner_url.rstrip("/")
        self._client = client

    def run_profile(
        self,
        *,
        project_id: str,
        workspace_path: str,
        profile: str,
        timeout_seconds: int | None = None,
    ) -> SandboxRunResult:
        if profile not in APPROVED_TEST_PROFILES:
            raise SecurityViolationError(
                f"Profile '{profile}' is not allowed. "
                f"Approved: {sorted(APPROVED_TEST_PROFILES)}"
            )

        effective_timeout = min(
            timeout_seconds or self.settings.sandbox_timeout_seconds,
            self.settings.sandbox_timeout_seconds,
        )
        payload = SandboxRunRequest(
            project_id=project_id,
            workspace_path=workspace_path,
            profile=cast(ApprovedProfile, profile),
            timeout_seconds=effective_timeout,
        )
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-DevAgent-Signature": hmac.new(
                self._token.encode("utf-8"),
                payload.model_dump_json().encode("utf-8"),
                "sha256",
            ).hexdigest(),
        }

        try:
            if self._client is not None:
                resp = self._client.post(
                    f"{self._base_url}/v1/run",
                    content=payload.model_dump_json(),
                    headers={**headers, "Content-Type": "application/json"},
                )
            else:
                with httpx.Client(timeout=effective_timeout + 10) as client:
                    resp = client.post(
                        f"{self._base_url}/v1/run",
                        content=payload.model_dump_json(),
                        headers={**headers, "Content-Type": "application/json"},
                    )
            if resp.status_code >= 400:
                raise SandboxError(
                    f"Sandbox runner rejected request with HTTP {resp.status_code}: "
                    f"{resp.text[:300]}"
                )
            result = SandboxRunResult.model_validate(resp.json())
        except SandboxError:
            raise
        except httpx.HTTPError as exc:
            raise SandboxError(f"Sandbox runner request failed: {exc}") from exc

        max_bytes = self.settings.sandbox_max_output_bytes
        result.stdout = result.stdout[:max_bytes]
        result.stderr = result.stderr[:max_bytes]
        return result


def build_sandbox_client(settings: Settings) -> SandboxClient:
    """Build the configured sandbox client."""
    if settings.sandbox_mode == "remote_runner":
        return HttpSandboxClient(settings)
    return DisabledSandboxClient()
