"""Isolated DevAgent Sandbox Runner HTTP service.

Deploy this service on a dedicated isolated host or VM—never inside the API container,
and never with the Docker socket mounted.
"""

import hmac
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

ALLOWED_PROFILES: dict[str, list[str]] = {
    "pytest": ["pytest", "-q"],
    "ruff": ["ruff", "check", "."],
    "mypy": ["mypy", "app"],
}

MAX_OUTPUT_BYTES = int(os.environ.get("SANDBOX_MAX_OUTPUT_BYTES", "20480"))
ALLOWED_WORKSPACES_ROOT = Path(
    os.environ.get("SANDBOX_WORKSPACES_ROOT", "/workspaces")
).resolve()
SHARED_TOKEN = os.environ.get("SANDBOX_SHARED_TOKEN", "")


class RunJobRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    workspace_path: str = Field(min_length=1, max_length=1024)
    profile: Literal["pytest", "ruff", "mypy"]
    timeout_seconds: int = Field(default=120, ge=5, le=300)


class RunJobResponse(BaseModel):
    executed: bool
    passed: bool
    exit_code: int
    profile: str
    stdout: str
    stderr: str
    duration_ms: int
    note: str = ""


app = FastAPI(title="DevAgent Isolated Sandbox Runner", version="0.1.0")


def _verify_auth(raw_body: bytes, authorization: str | None, signature: str | None) -> None:
    if not SHARED_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SANDBOX_SHARED_TOKEN is not configured on runner.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token, SHARED_TOKEN):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token")

    expected_sig = hmac.new(SHARED_TOKEN.encode("utf-8"), raw_body, "sha256").hexdigest()
    if not signature or not hmac.compare_digest(signature, expected_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid HMAC signature")


def _resolve_approved_workspace(workspace_path: str) -> Path:
    candidate = Path(workspace_path).resolve()
    if not candidate.is_relative_to(ALLOWED_WORKSPACES_ROOT):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace path is outside SANDBOX_WORKSPACES_ROOT.",
        )
    if not candidate.exists() or not candidate.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace directory not found on sandbox runner.",
        )
    return candidate


def _ignore_sensitive_copy(_src: str, names: list[str]) -> set[str]:
    blocked = {".git", ".venv", "venv", "__pycache__", "node_modules"}
    for name in names:
        if name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key")):
            blocked.add(name)
    return blocked


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "devagent-sandbox-runner"}


@app.post("/v1/run", response_model=RunJobResponse)
async def run_job(
    request: Request,
    authorization: str | None = Header(default=None),
    x_devagent_signature: str | None = Header(default=None),
) -> RunJobResponse:
    raw_body = await request.body()
    _verify_auth(raw_body, authorization, x_devagent_signature)

    payload = RunJobRequest.model_validate_json(raw_body)
    workspace = _resolve_approved_workspace(payload.workspace_path)
    cmd = ALLOWED_PROFILES[payload.profile]

    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="devagent-sbx-") as tmp_dir:
        work_copy = Path(tmp_dir) / "repo"
        shutil.copytree(workspace, work_copy, ignore=_ignore_sensitive_copy, symlinks=False)

        # Strip all host secrets/env variables before running project code
        clean_env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": tmp_dir,
            "TMPDIR": tmp_dir,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            proc = subprocess.run(  # noqa: S603
                cmd,
                cwd=work_copy,
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=payload.timeout_seconds,
                check=False,
            )
            duration_ms = int((time.monotonic() - start) * 1000)
            stdout = proc.stdout[:MAX_OUTPUT_BYTES]
            stderr = proc.stderr[:MAX_OUTPUT_BYTES]
            return RunJobResponse(
                executed=True,
                passed=proc.returncode == 0,
                exit_code=proc.returncode,
                profile=payload.profile,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                note="Executed in disposable sandbox copy.",
            )
        except subprocess.TimeoutExpired:
            duration_ms = int((time.monotonic() - start) * 1000)
            return RunJobResponse(
                executed=True,
                passed=False,
                exit_code=124,
                profile=payload.profile,
                stdout="",
                stderr=f"Execution timed out after {payload.timeout_seconds}s.",
                duration_ms=duration_ms,
                note="Timed out.",
            )
