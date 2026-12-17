"""Mandatory fail-closed push gate enforcing branch, sandbox, and secret-scan checks."""

from __future__ import annotations

from dataclasses import dataclass

from src.guards.branch_guard import validate_branch_name
from src.guards.secret_scanner import SecretScanResult
from src.logging_config import get_logger

_LOGGER = get_logger("guards.push_gate")


class PushGateError(RuntimeError):
    """Raised when one or more mandatory push-gate preconditions fail."""


@dataclass(frozen=True)
class PushGateDecision:
    """Auditable decision produced by the push gate."""

    allowed: bool
    branch: str
    sandbox_exit_code: int
    findings_count: int


def verify_push_gate(
    branch: str,
    sandbox_exit_code: int | None,
    scan_result: SecretScanResult | None,
) -> PushGateDecision:
    """Enforce all hard constraints before any automated git push is permitted.

    Fails closed if:
    - `branch` is protected (`main`, `master`) or invalid (`ai/<task>-YYYY-MM-DD`)
    - `sandbox_exit_code` is None or != 0
    - `scan_result` is None or contains any findings
    """
    validated_branch = validate_branch_name(branch)

    if sandbox_exit_code is None or sandbox_exit_code != 0:
        _LOGGER.warning(
            "push_gate_blocked",
            extra={
                "branch": validated_branch,
                "reason": "sandbox_failed",
                "sandbox_exit_code": sandbox_exit_code,
            },
        )
        raise PushGateError(
            f"Push blocked: Docker sandbox verification failed with exit code {sandbox_exit_code!r} (expected 0)."
        )

    if scan_result is None or not scan_result.is_clean:
        findings_count = len(scan_result.findings) if scan_result is not None else -1
        _LOGGER.warning(
            "push_gate_blocked",
            extra={
                "branch": validated_branch,
                "reason": "secret_scan_failed",
                "findings_count": findings_count,
            },
        )
        raise PushGateError(
            f"Push blocked: secret_scanner did not pass cleanly (findings={findings_count})."
        )

    _LOGGER.info(
        "push_gate_allowed",
        extra={
            "branch": validated_branch,
            "sandbox_exit_code": sandbox_exit_code,
            "findings_count": 0,
        },
    )
    return PushGateDecision(
        allowed=True,
        branch=validated_branch,
        sandbox_exit_code=sandbox_exit_code,
        findings_count=0,
    )
