"""Branch protection guards disallowing main/master and enforcing ai/<task>-YYYY-MM-DD."""

from __future__ import annotations

import re
from datetime import date

PROTECTED_BRANCHES: frozenset[str] = frozenset({"main", "master"})
FEATURE_BRANCH_PATTERN: re.Pattern[str] = re.compile(
    r"^ai/[a-z0-9][a-z0-9_-]*-\d{4}-\d{2}-\d{2}$"
)


class BranchProtectionError(ValueError):
    """Raised when a branch name is protected or violates feature-branch policy."""


def validate_branch_name(
    branch: str,
    protected_branches: tuple[str, ...] | frozenset[str] = PROTECTED_BRANCHES,
) -> str:
    """Validate that a branch is not protected and matches `ai/<task>-YYYY-MM-DD`."""
    if not isinstance(branch, str) or not branch.strip():
        raise BranchProtectionError("Branch name must be a non-empty string.")

    cleaned = branch.strip()
    if cleaned != branch:
        raise BranchProtectionError("Branch name must not contain leading/trailing whitespace.")

    protected_lower = {name.lower() for name in protected_branches} | {"main", "master"}
    if cleaned.lower() in protected_lower:
        raise BranchProtectionError(
            f"Automated operations on protected branch '{cleaned}' are strictly disallowed."
        )

    if not FEATURE_BRANCH_PATTERN.match(cleaned):
        raise BranchProtectionError(
            f"Branch '{cleaned}' must match required format 'ai/<task>-YYYY-MM-DD' "
            "(lowercase alphanumeric, hyphens, underscores)."
        )

    return cleaned


def build_feature_branch_name(task: str, target_date: date | None = None) -> str:
    """Build a compliant `ai/<task>-YYYY-MM-DD` branch name from a task slug."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", task.strip().lower()).strip("-_")
    if not slug:
        raise BranchProtectionError("Task name must contain at least one alphanumeric character.")
    stamp = (target_date or date.today()).isoformat()
    candidate = f"ai/{slug}-{stamp}"
    return validate_branch_name(candidate)
