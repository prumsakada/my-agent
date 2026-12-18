"""FastAPI dependencies for DB sessions, services, auth, and rate limiting."""

import secrets
import time
from collections import defaultdict, deque
from collections.abc import Generator
from threading import Lock
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.repositories import AuditRepository, ProjectRepository, TaskRepository
from app.services.project_service import ProjectService
from app.services.task_service import TaskService

_bearer_scheme = HTTPBearer(auto_error=False)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-client IP sliding-window rate limiter."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Try again shortly.",
                )
            bucket.append(now)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Provide a request-scoped SQLAlchemy session from app state."""
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def require_api_auth(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Enforce bearer token auth when configured or outside local development."""
    # Rate limit check first
    limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        client_host = request.client.host if request.client else "unknown"
        limiter.check(client_host)

    expected = settings.api_auth_token.get_secret_value() if settings.api_auth_token else None
    if expected is None:
        if settings.app_env == "production":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API authentication token is not configured.",
            )
        return

    if credentials is None or not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing bearer token.",
        )


def get_project_service(db: Annotated[Session, Depends(get_db)]) -> ProjectService:
    return ProjectService(ProjectRepository(db))


def get_task_service(db: Annotated[Session, Depends(get_db)]) -> TaskService:
    return TaskService(
        task_repo=TaskRepository(db),
        project_repo=ProjectRepository(db),
        audit_repo=AuditRepository(db),
    )
