"""Structured logging setup with automatic secret redaction."""

import logging
import re
from typing import Any

import structlog
from structlog.types import EventDict, Processor

_SECRET_KEY_MARKERS = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "passwd",
    "authorization",
    "private_key",
    "credential",
)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b")


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        masked = _BEARER_RE.sub(r"\1[REDACTED]", value)
        masked = _SK_RE.sub("[REDACTED_KEY]", masked)
        return masked
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if _is_secret_key(str(k)) else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def _is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in _SECRET_KEY_MARKERS)


def redact_secrets_processor(
    _logger: Any, _method_name: str, event_dict: EventDict
) -> EventDict:
    """Structlog processor that redacts potential secrets from log fields."""
    sanitized: EventDict = {}
    for key, value in event_dict.items():
        if _is_secret_key(key):
            sanitized[key] = "[REDACTED]"
        else:
            sanitized[key] = _redact_value(value)
    return sanitized


def configure_logging(log_level: str = "INFO", *, json_logs: bool = False) -> None:
    """Configure stdlib logging and structlog processors."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(message)s")

    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_secrets_processor,
    ]

    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)
