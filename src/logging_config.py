"""Centralized structured JSON logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_GITHUB_PAT]"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"sk-[A-Za-z0-9\-_]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"), "[REDACTED_STRIPE_KEY]"),
    (
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(r"(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s]+:[^\s]+@[^\s]+", re.IGNORECASE),
        "[REDACTED_DB_URI]",
    ),
    (
        re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\S+"),
        "[REDACTED_DISCORD_WEBHOOK]",
    ),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_secrets(value: str) -> str:
    """Mask known token, API key, and webhook URL patterns in log strings."""
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): _sanitize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    return value


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        for key, val in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_"):
                payload[key] = _sanitize_value(val)
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


class LogRingBufferHandler(logging.Handler):
    """Thread-safe ring buffer capturing redacted structured log entries for the control plane."""

    def __init__(self, maxlen: int = 250) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._entries: deque[dict[str, str]] = deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = redact_secrets(record.getMessage())
            extras: list[str] = []
            for key, val in record.__dict__.items():
                if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_"):
                    extras.append(f"{key}={_sanitize_value(val)}")
            full_msg = f"{msg} ({', '.join(extras)})" if extras else msg
            entry = {
                "id": f"log-{int(record.created * 1000)}-{len(self._entries)}",
                "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%H:%M:%S"),
                "level": "WARN" if record.levelname == "WARNING" else record.levelname,
                "mod": record.name.removeprefix("maintainer."),
                "msg": redact_secrets(full_msg),
            }
            with self._lock:
                self._entries.append(entry)
        except Exception:  # noqa: BLE001
            pass

    def recent(self, limit: int = 200) -> list[dict[str, str]]:
        with self._lock:
            items = list(self._entries)
        return items[-limit:]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_RING_BUFFER = LogRingBufferHandler()
_CONFIGURED_LEVEL: int | None = None


def get_recent_logs(limit: int = 200) -> list[dict[str, str]]:
    """Return recent redacted log entries from the in-memory ring buffer."""
    return _RING_BUFFER.recent(limit=limit)


def clear_recent_logs() -> None:
    """Clear the in-memory log ring buffer."""
    _RING_BUFFER.clear()


def configure_logging(level: str | None = None) -> None:
    """Configure package logger with structured JSON output on stderr and ring buffer."""
    global _CONFIGURED_LEVEL
    if level is not None:
        _CONFIGURED_LEVEL = getattr(logging, level.upper(), logging.INFO)
    elif _CONFIGURED_LEVEL is None:
        _CONFIGURED_LEVEL = logging.INFO

    resolved_level = _CONFIGURED_LEVEL
    pkg_logger = logging.getLogger("maintainer")
    pkg_logger.setLevel(resolved_level)
    if not pkg_logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(StructuredJsonFormatter())
        pkg_logger.addHandler(handler)
    if _RING_BUFFER not in pkg_logger.handlers:
        pkg_logger.addHandler(_RING_BUFFER)
    for handler in pkg_logger.handlers:
        handler.setLevel(resolved_level)
    pkg_logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a structured logger namespaced under `maintainer`."""
    configure_logging(None)
    normalized = name if name.startswith("maintainer.") else f"maintainer.{name}"
    return logging.getLogger(normalized)
