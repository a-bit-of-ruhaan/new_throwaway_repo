"""Unit tests for Phase 3 branch safety, repo allowlist, and autonomy tier policy."""

from __future__ import annotations

import pytest

from src.github_tools import (
    AutonomyTier,
    DiffStats,
    ProtectedBranchError,
    RepoNotAllowedError,
    TaskCategory,
    assert_repo_allowed,
    assert_safe_branch,
    build_feature_branch_name,
    is_protected_branch,
    resolve_autonomy_tier,
)


def test_assert_repo_allowed() -> None:
    """Allow listed repos and reject unapproved repositories."""
    assert_repo_allowed("acme/demo", ["acme/demo", "org/tools"])
    assert_repo_allowed("ACME/Demo", ["acme/demo"])
    with pytest.raises(RepoNotAllowedError):
        assert_repo_allowed("evil/repo", ["acme/demo"])


@pytest.mark.parametrize(
    "branch",
    ["main", "master", "MAIN", "production", "prod", "develop", "release/v1.0", "hotfix/auth"],
)
def test_protected_branches_are_blocked(branch: str) -> None:
    """Reject protected, release, and hotfix branches."""
    assert is_protected_branch(branch) is True
    with pytest.raises(ProtectedBranchError):
        assert_safe_branch(branch)


def test_custom_default_branch_and_non_ai_prefix_blocked() -> None:
    """Block custom default branch names and branches without ai/ prefix."""
    assert is_protected_branch("trunk", default_branch="trunk") is True
    with pytest.raises(ProtectedBranchError):
        assert_safe_branch("trunk", default_branch="trunk")
    with pytest.raises(ProtectedBranchError):
        assert_safe_branch("feature/add-tests", default_branch="main")

    assert_safe_branch("ai/add-tests-2026-12-17", default_branch="main")


def test_build_feature_branch_name_sanitizes_and_deduplicates() -> None:
    """Sanitize slugs to <= 40 chars and append numeric suffixes on collision."""
    long_slug = "Fix Very Long Task Name With Spaces & Symbols!!!"
    branch = build_feature_branch_name(long_slug, date_str="2026-12-17")
    assert branch.startswith("ai/")
    assert branch.endswith("-2026-12-17")
    slug_part = branch.removeprefix("ai/").removesuffix("-2026-12-17")
    assert len(slug_part) <= 40
    assert slug_part == "fix-very-long-task-name-with-spaces-symb"

    existing = {
        "ai/docs-fix-2026-12-17",
        "ai/docs-fix-2026-12-17-2",
    }
    unique = build_feature_branch_name(
        "docs fix",
        existing_branches=existing,
        date_str="2026-12-17",
    )
    assert unique == "ai/docs-fix-2026-12-17-3"


def test_resolve_autonomy_tier_rules() -> None:
    """Verify deterministic tier escalation and Tier 2 boundaries."""
    # Small markdown docs change -> Tier 2
    assert (
        resolve_autonomy_tier(
            TaskCategory.DOCS_SYNC,
            DiffStats(files=["README.md", "docs/guide.md"], insertions=10, deletions=5),
            tier2_max_diff_lines=120,
        )
        == AutonomyTier.TIER_2_AUTO_MERGE
    )

    # Docs change touching sensitive workflow -> escalates to Tier 3
    assert (
        resolve_autonomy_tier(
            TaskCategory.DOCS_SYNC,
            DiffStats(files=[".github/workflows/ci.yml"], insertions=2, deletions=1),
        )
        == AutonomyTier.TIER_3_HUMAN_APPROVAL
    )

    # Docs change exceeding max diff lines -> escalates to Tier 1
    assert (
        resolve_autonomy_tier(
            TaskCategory.DOCS_SYNC,
            DiffStats(files=["README.md"], insertions=100, deletions=30),
            tier2_max_diff_lines=120,
        )
        == AutonomyTier.TIER_1_SAFE_PR
    )

    # Formatting small python file -> Tier 2
    assert (
        resolve_autonomy_tier(
            TaskCategory.FORMATTING,
            DiffStats(files=["src/app.py"], insertions=8, deletions=8),
        )
        == AutonomyTier.TIER_2_AUTO_MERGE
    )

    # Tests hygiene -> Tier 1 (or Tier 3 if massive)
    assert (
        resolve_autonomy_tier(
            TaskCategory.TESTS_HYGIENE,
            DiffStats(files=["tests/test_app.py"], insertions=40, deletions=10),
        )
        == AutonomyTier.TIER_1_SAFE_PR
    )

    # High-risk categories always Tier 3
    for cat in (
        TaskCategory.REFACTOR,
        TaskCategory.SECURITY_PATCH,
        TaskCategory.DEPENDENCY_UPDATE,
        TaskCategory.ISSUE_TO_CODE,
    ):
        assert (
            resolve_autonomy_tier(
                cat,
                DiffStats(files=["src/app.py"], insertions=2, deletions=1),
            )
            == AutonomyTier.TIER_3_HUMAN_APPROVAL
        )
