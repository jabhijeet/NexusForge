"""Structured logging configuration with secret redaction."""

from __future__ import annotations

import logging
import re

_SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(OPENAI_API_KEY\s*=\s*)\S+", re.IGNORECASE),
    re.compile(r"(ANTHROPIC_API_KEY\s*=\s*)\S+", re.IGNORECASE),
    re.compile(r"(Bearer\s+)\S+", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"),
]

_REDACTED = "[REDACTED]"


def _redact(text: str) -> str:
    """Replace known secret patterns in *text* with [REDACTED]."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(
            lambda m: (m.group(1) + _REDACTED) if m.lastindex else _REDACTED,
            text,
        )
    return text


class _RedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact(str(record.msg))
        record.args = tuple(
            _redact(str(a)) if isinstance(a, str) else a for a in (record.args or ())
        )
        return True


def configure(level: int = logging.INFO) -> None:
    """Configure root logging with structured output and secret redaction.

    Args:
        level: Minimum log level for the root logger. Defaults to INFO.
    """
    handler = logging.StreamHandler()
    handler.addFilter(_RedactingFilter())
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)-8s %(name)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )

    root = logging.getLogger()
    root.setLevel(level)
    # Avoid duplicate handlers if configure() is called multiple times
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        root.addHandler(handler)
