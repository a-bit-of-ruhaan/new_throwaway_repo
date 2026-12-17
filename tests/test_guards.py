"""Unit tests for Phase 1 safety guards (branch protection, secret scanner, push gate)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from src.guards import (
    BranchProtectionError,
    BudgetGuard,
    PushGateError,
    build_feature_branch_name,
    has_secrets,
    scan_directory,
    scan_files,
    scan_text,
    validate_branch_name,
    verify_push_gate,
)


@pytest.mark.parametrize("protected", ["main", "master", "MAIN", "Master"])
def test_validate_branch_name_blocks_protected_branches(protected: str) -> None:
    """Protected branches must always be rejected."""
    with pytest.raises(BranchProtectionError):
        validate_branch_name(protected)


@pytest.mark.parametrize(
    "invalid",
    ["", "   ", "feature/fix-bug", "ai/fix-bug", "ai/Fix-2026-12-17", "ai/task-2026-12-17 "],
)
def test_validate_branch_name_rejects_non_conforming_branches(invalid: str) -> None:
    """Non-conforming or malformed branch names must fail closed."""
    with pytest.raises(BranchProtectionError):
        validate_branch_name(invalid)


def test_validate_and_build_feature_branch_name() -> None:
    """Compliant feature branch names pass validation."""
    branch = build_feature_branch_name("Fix Typo!", target_date=date(2026, 12, 17))
    assert branch == "ai/fix-typo-2026-12-17"
    assert validate_branch_name(branch) == "ai/fix-typo-2026-12-17"


def test_secret_scanner_detects_secrets_and_passes_clean_files(tmp_path: Path) -> None:
    """Secret scanner flags credentials and passes clean source files."""
    clean_file = tmp_path / "app.py"
    clean_file.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    assert scan_directory(tmp_path).is_clean is True

    leaky_file = tmp_path / "leak.py"
    leaky_file.write_text('TOKEN = "ghp_1234567890abcdefghij1234567890"\n', encoding="utf-8")
    result = scan_directory(tmp_path)
    assert result.is_clean is False
    assert result.findings[0].rule_id == "github_token"


def test_push_gate_enforces_all_preconditions() -> None:
    """Push gate allows only compliant branch + exit_code 0 + clean secret scan."""
    clean = scan_text("print('ok')")
    dirty = scan_text("AKIAIOSFODNN7EXAMPLE")

    decision = verify_push_gate("ai/fix-tests-2026-12-17", sandbox_exit_code=0, scan_result=clean)
    assert decision.allowed is True

    with pytest.raises(BranchProtectionError):
        verify_push_gate("main", sandbox_exit_code=0, scan_result=clean)

    with pytest.raises(PushGateError):
        verify_push_gate("ai/fix-tests-2026-12-17", sandbox_exit_code=1, scan_result=clean)

    with pytest.raises(PushGateError):
        verify_push_gate("ai/fix-tests-2026-12-17", sandbox_exit_code=None, scan_result=clean)

    with pytest.raises(PushGateError):
        verify_push_gate("ai/fix-tests-2026-12-17", sandbox_exit_code=0, scan_result=dirty)

    with pytest.raises(PushGateError):
        verify_push_gate("ai/fix-tests-2026-12-17", sandbox_exit_code=0, scan_result=None)


def test_secret_scanner_flags_env_file_and_budget_guard(tmp_path: Path) -> None:
    """Ensure scan_files(repo, changed) flags .env and BudgetGuard enforces limits."""
    (tmp_path / ".env").write_text("DUMMY=1\n", encoding="utf-8")
    findings = scan_files(tmp_path, [".env"])
    assert has_secrets(findings) is True
    assert findings[0].rule_id == "env_file"

    budget = BudgetGuard(max_prs=2)
    assert budget.can_open_pr() is True
    budget.record_pr(1)
    assert budget.remaining_prs == 1
    assert budget.can_open_pr() is True
    budget.record_pr(1)
    assert budget.can_open_pr() is False
