"""Deterministic branch safety, repo allowlist, and tiered autonomy policy."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from src.github_tools.models import (
    AutonomyTier,
    DiffStats,
    ProtectedBranchError,
    RepoNotAllowedError,
    TaskCategory,
)

PROTECTED_BRANCH_NAMES: frozenset[str] = frozenset(
    {"main", "master", "production", "prod", "develop"}
)

SENSITIVE_PATH_PREFIXES: tuple[str, ...] = (
    ".github/workflows/",
    "docker/",
    "Dockerfile",
    "pyproject.toml",
    "requirements",
    "package.json",
    "package-lock.json",
    ".env",
)

_DOCS_EXTENSIONS: frozenset[str] = frozenset({".md", ".rst", ".txt"})
_EXECUTABLE_OR_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".exe", ".dll", ".so", ".dylib"}
)
_TIER3_CATEGORIES: frozenset[TaskCategory] = frozenset(
    {
        TaskCategory.REFACTOR,
        TaskCategory.SECURITY_PATCH,
        TaskCategory.DEPENDENCY_UPDATE,
        TaskCategory.ISSUE_TO_CODE,
        TaskCategory.BUG_FIX,
        TaskCategory.RELIABILITY_IMPROVEMENT,
        TaskCategory.PERFORMANCE_OPTIMIZATION,
        TaskCategory.MAINTAINABILITY_REFACTOR,
        TaskCategory.OBSERVABILITY_IMPROVEMENT,
        TaskCategory.CONFIGURATION_CLEANUP,
        TaskCategory.ARCHITECTURE_PROPOSAL,
        TaskCategory.MODULE_EXTRACTION,
    }
)


def assert_repo_allowed(repo_full_name: str, allowed_repos: list[str]) -> None:
    """Verify `repo_full_name` is explicitly included in `allowed_repos`."""
    normalized = repo_full_name.strip().lower()
    allowed_set = {repo.strip().lower() for repo in allowed_repos if repo.strip()}
    if not normalized or normalized not in allowed_set:
        raise RepoNotAllowedError(
            f"Repository '{repo_full_name}' is not in the opted-in allowlist."
        )


def is_protected_branch(branch_name: str, default_branch: str | None = None) -> bool:
    """Return True if `branch_name` is a protected, default, release, or hotfix branch."""
    cleaned = branch_name.strip().lower()
    if not cleaned:
        return True
    if cleaned in PROTECTED_BRANCH_NAMES:
        return True
    if default_branch and cleaned == default_branch.strip().lower():
        return True
    if cleaned.startswith("release/") or cleaned.startswith("hotfix/"):
        return True
    return False


def assert_safe_branch(branch_name: str, default_branch: str | None = None) -> None:
    """Ensure `branch_name` is not protected and lives under the `ai/` prefix."""
    if is_protected_branch(branch_name, default_branch=default_branch):
        raise ProtectedBranchError(
            f"Operation on protected branch '{branch_name}' is strictly disallowed."
        )
    if not branch_name.startswith("ai/"):
        raise ProtectedBranchError(
            f"Feature branch '{branch_name}' must start with 'ai/'."
        )


def build_feature_branch_name(
    task_slug: str,
    existing_branches: set[str] | None = None,
    date_str: str | None = None,
) -> str:
    """Build a unique `ai/<sanitized-slug>-YYYY-MM-DD` feature branch name."""
    ascii_slug = task_slug.encode("ascii", errors="ignore").decode("ascii").lower()
    sanitized = re.sub(r"[^a-z0-9-]+", "-", ascii_slug)
    sanitized = re.sub(r"-{2,}", "-", sanitized).strip("-")
    sanitized = sanitized[:40].strip("-")
    if not sanitized:
        sanitized = "task"

    stamp = date_str or datetime.now(timezone.utc).date().isoformat()
    base_name = f"ai/{sanitized}-{stamp}"
    existing = existing_branches or set()
    if base_name not in existing:
        return base_name

    suffix = 2
    while f"{base_name}-{suffix}" in existing:
        suffix += 1
    return f"{base_name}-{suffix}"


def _normalize_repo_rel_path(path_str: str) -> str:
    normalized = path_str.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.lstrip("/")


def _is_sensitive_path(path_str: str) -> bool:
    normalized = _normalize_repo_rel_path(path_str)
    basename = Path(normalized).name
    for prefix in SENSITIVE_PATH_PREFIXES:
        if prefix.endswith("/"):
            if normalized.startswith(prefix):
                return True
        elif prefix in {"Dockerfile", "requirements", ".env"}:
            if normalized.startswith(prefix) or basename.startswith(prefix):
                return True
        else:
            if normalized == prefix or basename == prefix:
                return True
    return False


def _is_strictly_docs_file(path_str: str) -> bool:
    normalized = _normalize_repo_rel_path(path_str)
    if normalized.startswith("docs/"):
        return Path(normalized).suffix.lower() not in _EXECUTABLE_OR_BINARY_EXTENSIONS
    return Path(normalized).suffix.lower() in _DOCS_EXTENSIONS


def _is_safe_formatting_file(path_str: str) -> bool:
    normalized = _normalize_repo_rel_path(path_str)
    suffix = Path(normalized).suffix.lower()
    return suffix not in _EXECUTABLE_OR_BINARY_EXTENSIONS


def resolve_autonomy_tier(
    task_category: TaskCategory,
    diff_stats: DiffStats,
    tier2_max_diff_lines: int = 120,
) -> AutonomyTier:
    """Resolve deterministic autonomy tier from task category, files, and diff size."""
    if task_category in _TIER3_CATEGORIES:
        return AutonomyTier.TIER_3_HUMAN_APPROVAL

    if any(_is_sensitive_path(file_path) for file_path in diff_stats.files):
        return AutonomyTier.TIER_3_HUMAN_APPROVAL

    if task_category == TaskCategory.DOCS_SYNC:
        if (
            diff_stats.files
            and diff_stats.total_lines <= tier2_max_diff_lines
            and all(_is_strictly_docs_file(f) for f in diff_stats.files)
        ):
            return AutonomyTier.TIER_2_AUTO_MERGE
        return AutonomyTier.TIER_1_SAFE_PR

    if task_category == TaskCategory.FORMATTING:
        if (
            diff_stats.files
            and diff_stats.total_lines <= tier2_max_diff_lines
            and all(_is_safe_formatting_file(f) for f in diff_stats.files)
        ):
            return AutonomyTier.TIER_2_AUTO_MERGE
        return AutonomyTier.TIER_1_SAFE_PR

    if task_category == TaskCategory.TESTS_HYGIENE:
        if diff_stats.total_lines > tier2_max_diff_lines * 3:
            return AutonomyTier.TIER_3_HUMAN_APPROVAL
        return AutonomyTier.TIER_1_SAFE_PR

    return AutonomyTier.TIER_3_HUMAN_APPROVAL
