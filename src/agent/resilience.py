"""Resilience, retry backoff, circuit breaker, and git workspace self-healing utilities."""

from __future__ import annotations

import random
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from src.logging_config import get_logger

_LOGGER = get_logger("agent.resilience")
T = TypeVar("T")


def _extract_retry_after(exc: BaseException) -> float | None:
    headers = getattr(exc, "headers", None) or getattr(
        getattr(exc, "response", None), "headers", None
    )
    if headers is None or not hasattr(headers, "get"):
        return None
    retry_after = headers.get("Retry-After") or headers.get("retry-after")
    if retry_after and str(retry_after).strip().isdigit():
        return min(float(str(retry_after).strip()), 120.0)
    reset_ts = headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset")
    remaining = headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining")
    if str(remaining) == "0" and reset_ts and str(reset_ts).strip().isdigit():
        return min(max(1.0, float(str(reset_ts).strip()) - time.time() + 2.0), 120.0)
    return None


def retry_with_backoff(
    fn: Callable[[], T],
    *,
    max_attempts: int = 4,
    base_delay: float = 1.5,
    max_delay: float = 45.0,
    retryable_exceptions: tuple[type[BaseException], ...] = (
        TimeoutError,
        ConnectionError,
        OSError,
    ),
    operation_name: str = "external_call",
    sleep_fn: Callable[[float], None] | None = None,
) -> T:
    """Execute `fn` with exponential backoff, jitter, and Retry-After / X-RateLimit-Reset awareness."""
    sleeper = sleep_fn or time.sleep
    last_exc: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except retryable_exceptions as exc:
            last_exc = exc
            if attempt >= max_attempts:
                break
            sleep_for = _extract_retry_after(exc) or min(
                max_delay, base_delay * (2 ** (attempt - 1)) + random.uniform(0.1, 1.0)
            )
            _LOGGER.warning(
                "transient_call_retrying",
                extra={
                    "operation": operation_name,
                    "attempt": attempt,
                    "max_attempts": max_attempts,
                    "sleep_seconds": round(sleep_for, 2),
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
            sleeper(sleep_for)
    assert last_exc is not None
    raise last_exc


@dataclass
class InfrastructureCircuitBreaker:
    """Thread-safe circuit breaker tripping after consecutive infrastructure outages."""

    failure_threshold: int = 3
    consecutive_failures: int = 0
    tripped_reason: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def is_open(self) -> bool:
        """Return True when consecutive failures reached `failure_threshold`."""
        with self._lock:
            return self.tripped_reason is not None

    def record_success(self) -> None:
        """Reset consecutive infrastructure failure counter on any clean repo run."""
        with self._lock:
            self.consecutive_failures = 0

    def record_infra_failure(self, reason: str) -> None:
        """Record an infrastructure failure and trip the breaker at threshold."""
        with self._lock:
            self.consecutive_failures += 1
            if self.consecutive_failures >= self.failure_threshold:
                self.tripped_reason = (
                    f"Circuit breaker opened after {self.consecutive_failures} consecutive "
                    f"infrastructure failures. Last error: {reason}"
                )
                _LOGGER.error(
                    "infrastructure_circuit_breaker_tripped",
                    extra={"failures": self.consecutive_failures, "reason": reason},
                )


class WorkspaceHealer:
    """Repairs stale `.git/index.lock` files and purges corrupted workspaces before git ops."""

    def __init__(self, workspace_root: Path, stale_lock_seconds: int = 900) -> None:
        self.workspace_root: Path = Path(workspace_root)
        self.stale_lock_seconds: int = stale_lock_seconds

    def repo_dir(self, repo_full_name: str) -> Path:
        """Return local directory path for `owner/repo` inside `workspace_root`."""
        return self.workspace_root / repo_full_name.replace("/", "__")

    def ensure_healthy(self, repo_full_name: str) -> None:
        """Clear stale git locks or purge corrupt clones so the next git operation starts clean."""
        target = self.repo_dir(repo_full_name)
        if not target.exists():
            return

        index_lock = target / ".git" / "index.lock"
        if index_lock.exists():
            age = time.time() - index_lock.stat().st_mtime
            if age > self.stale_lock_seconds:
                _LOGGER.warning(
                    "removing_stale_git_index_lock",
                    extra={"repo": repo_full_name, "age_seconds": round(age, 1)},
                )
                index_lock.unlink(missing_ok=True)

        try:
            proc = subprocess.run(
                ["git", "-C", str(target), "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
                timeout=15,
                shell=False,
                check=False,
            )
            if proc.returncode != 0 or proc.stdout.strip() != "true":
                raise RuntimeError(proc.stderr.strip() or "invalid git worktree")
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "purging_corrupt_workspace",
                extra={"repo": repo_full_name, "error": str(exc)},
            )
            shutil.rmtree(target, ignore_errors=True)


def is_infra_exception(exc: BaseException) -> bool:
    """Return True if an exception reflects an external infrastructure outage."""
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    markers = (
        "dockerunavailable",
        "dockerexception",
        "resourceexhausted",
        "all gemini api keys",
        "connectionerror",
        "badcredentials",
    )
    return any(marker in name or marker in msg for marker in markers)
