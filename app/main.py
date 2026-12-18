"""FastAPI application entrypoint and exception mapping."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from app import __version__
from app.api.deps import SlidingWindowRateLimiter
from app.api.routes import health, projects, tasks
from app.config import Settings, get_settings
from app.database.repositories import AuditRepository, ProjectRepository, TaskRepository
from app.database.session import create_db_engine, create_session_factory, init_db_schema
from app.exceptions import (
    ApprovalRequiredError,
    BudgetExceededError,
    ConfigurationError,
    DevAgentError,
    InvalidStateTransitionError,
    NotFoundError,
    PaidApiBlockedError,
    ProviderError,
    SandboxError,
    SecurityViolationError,
)
from app.logging import configure_logging, get_logger
from app.schemas import ErrorResponse
from app.services.task_service import TaskService

logger = get_logger(__name__)

_EXCEPTION_STATUS_MAP: dict[type[DevAgentError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConfigurationError: status.HTTP_400_BAD_REQUEST,
    InvalidStateTransitionError: status.HTTP_409_CONFLICT,
    ApprovalRequiredError: status.HTTP_409_CONFLICT,
    SecurityViolationError: status.HTTP_403_FORBIDDEN,
    PaidApiBlockedError: status.HTTP_403_FORBIDDEN,
    BudgetExceededError: status.HTTP_402_PAYMENT_REQUIRED,
    ProviderError: status.HTTP_502_BAD_GATEWAY,
    SandboxError: status.HTTP_502_BAD_GATEWAY,
}


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    auto_init_schema: bool = False,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level, json_logs=cfg.log_json)

    db_engine = engine or create_db_engine(cfg)
    session_factory = create_session_factory(db_engine)
    if auto_init_schema:
        init_db_schema(db_engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Safely mark interrupted running tasks on startup so they don't stay orphaned.
        with session_factory() as session:
            service = TaskService(
                task_repo=TaskRepository(session),
                project_repo=ProjectRepository(session),
                audit_repo=AuditRepository(session),
            )
            try:
                recovered = service.recover_interrupted_tasks()
                if recovered:
                    logger.warning("recovered_interrupted_tasks", count=len(recovered))
            except Exception as exc:
                # Schema may not be migrated yet during initial container boot.
                logger.debug("startup_recovery_skipped", reason=str(exc))
        yield
        if engine is None:
            db_engine.dispose()

    application = FastAPI(
        title="DevAgent API",
        version=__version__,
        description="Internal API for the DevAgent multi-agent developer assistant.",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.engine = db_engine
    application.state.session_factory = session_factory
    application.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=cfg.api_rate_limit_per_minute
    )

    @application.exception_handler(DevAgentError)
    async def handle_domain_error(_request: Request, exc: DevAgentError) -> JSONResponse:
        status_code = _EXCEPTION_STATUS_MAP.get(type(exc), status.HTTP_400_BAD_REQUEST)
        payload = ErrorResponse(code=exc.code, message=exc.message, details=exc.details)
        return JSONResponse(status_code=status_code, content=payload.model_dump())

    application.include_router(health.router)
    application.include_router(projects.router)
    application.include_router(tasks.router)
    return application


app = create_app()
