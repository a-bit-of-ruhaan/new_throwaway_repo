"""Unit tests for Phase 3 GitHubClient using mocked PyGithub objects."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.github_tools import (
    AutonomyTier,
    BudgetExceededError,
    GitHubClient,
    RepoNotAllowedError,
    TaskCategory,
    VerificationGateError,
)
from src.guards import BudgetGuard
from src.sandbox.models import SandboxResult


def _passing_results() -> list[SandboxResult]:
    return [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=0,
            stdout="ok\n",
            stderr="",
            duration_seconds=0.5,
        )
    ]


def _make_client(
    *,
    allowed_repos: list[str] | None = None,
    max_prs: int = 3,
) -> tuple[GitHubClient, MagicMock, BudgetGuard]:
    gh = MagicMock()
    budget = BudgetGuard(max_prs=max_prs)
    client = GitHubClient(
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=allowed_repos or ["acme/demo"],
        budget_guard=budget,
        github_instance=gh,
    )
    return client, gh, budget


def test_repo_not_allowed_raises() -> None:
    """Reject API calls for repositories outside the allowlist."""
    client, _, _ = _make_client(allowed_repos=["acme/demo"])
    with pytest.raises(RepoNotAllowedError):
        client.get_repo_metadata("other/repo")


def test_check_rate_limit_parses_resources_core() -> None:
    """Parse remaining, limit, and ISO reset timestamp from resources.core."""
    client, gh, _ = _make_client()
    reset_dt = datetime(2026, 12, 17, 13, 0, 0, tzinfo=timezone.utc)
    gh.get_rate_limit.return_value = SimpleNamespace(
        resources=SimpleNamespace(
            core=SimpleNamespace(remaining=4950, limit=5000, reset=reset_dt)
        )
    )

    info = client.check_rate_limit()
    assert info.remaining == 4950
    assert info.limit == 5000
    assert info.reset_iso == reset_dt.isoformat()


def test_list_ai_ready_issues_excludes_pull_requests() -> None:
    """Ensure PR objects returned by GitHub's issues endpoint are skipped."""
    client, gh, _ = _make_client()
    repo = MagicMock()
    gh.get_repo.return_value = repo

    real_issue = SimpleNamespace(
        number=12,
        title="Fix docs",
        body="Update README",
        labels=[SimpleNamespace(name="ai-ready")],
        html_url="https://github.com/acme/demo/issues/12",
        pull_request=None,
    )
    pr_as_issue = SimpleNamespace(
        number=13,
        title="Some PR",
        body="PR body",
        labels=[SimpleNamespace(name="ai-ready")],
        html_url="https://github.com/acme/demo/pull/13",
        pull_request=SimpleNamespace(url="https://api.github.com/..."),
    )
    repo.get_issues.return_value = [real_issue, pr_as_issue]

    issues = client.list_ai_ready_issues("acme/demo", label="ai-ready")
    assert len(issues) == 1
    assert issues[0].number == 12
    assert issues[0].title == "Fix docs"


def test_open_pull_request_tiers_budget_and_deduplication() -> None:
    """Verify draft flags, sandbox gate, budget cap, and existing PR deduplication."""
    client, gh, budget = _make_client(max_prs=2)
    repo = MagicMock()
    gh.get_repo.return_value = repo

    # Missing/failing sandbox raises VerificationGateError
    with pytest.raises(VerificationGateError):
        client.open_pull_request(
            repo_full_name="acme/demo",
            title="Bad PR",
            body="Body",
            head_branch="ai/fix-2026-12-17",
            base_branch="main",
            tier=AutonomyTier.TIER_1_SAFE_PR,
            task_category=TaskCategory.TESTS_HYGIENE,
            sandbox_results=[],
        )

    # Deduplicate existing open PR without incrementing budget
    existing_pr = SimpleNamespace(
        number=77,
        html_url="https://github.com/acme/demo/pull/77",
        draft=False,
    )
    repo.get_pulls.return_value = [existing_pr]
    reused = client.open_pull_request(
        repo_full_name="acme/demo",
        title="Existing PR",
        body="Body",
        head_branch="ai/fix-2026-12-17",
        base_branch="main",
        tier=AutonomyTier.TIER_1_SAFE_PR,
        task_category=TaskCategory.TESTS_HYGIENE,
        sandbox_results=_passing_results(),
    )
    assert reused.created is False
    assert reused.number == 77
    assert budget.prs_opened == 0

    # New Tier 3 PR -> draft=True and budget increments
    repo.get_pulls.return_value = []
    repo.create_pull.return_value = SimpleNamespace(
        number=78,
        html_url="https://github.com/acme/demo/pull/78",
    )
    pr_tier3 = client.open_pull_request(
        repo_full_name="acme/demo",
        title="Refactor module",
        body="Details",
        head_branch="ai/refactor-2026-12-17",
        base_branch="main",
        tier=AutonomyTier.TIER_3_HUMAN_APPROVAL,
        task_category=TaskCategory.REFACTOR,
        sandbox_results=_passing_results(),
    )
    assert pr_tier3.created is True
    assert pr_tier3.draft is True
    assert repo.create_pull.call_args.kwargs["draft"] is True
    assert "**Autonomy Tier:** `tier_3_human_approval`" in repo.create_pull.call_args.kwargs["body"]
    assert budget.prs_opened == 1

    # New Tier 1 PR -> draft=False and budget hits max_prs=2
    repo.create_pull.return_value = SimpleNamespace(
        number=79,
        html_url="https://github.com/acme/demo/pull/79",
    )
    pr_tier1 = client.open_pull_request(
        repo_full_name="acme/demo",
        title="Docs update",
        body="Docs",
        head_branch="ai/docs-2026-12-17",
        base_branch="main",
        tier=AutonomyTier.TIER_2_AUTO_MERGE,
        task_category=TaskCategory.DOCS_SYNC,
        sandbox_results=_passing_results(),
    )
    assert pr_tier1.created is True
    assert pr_tier1.draft is False
    assert repo.create_pull.call_args.kwargs["draft"] is False
    assert budget.prs_opened == 2

    # Next PR blocked by budget
    with pytest.raises(BudgetExceededError):
        client.open_pull_request(
            repo_full_name="acme/demo",
            title="Over budget",
            body="Body",
            head_branch="ai/extra-2026-12-17",
            base_branch="main",
            tier=AutonomyTier.TIER_1_SAFE_PR,
            task_category=TaskCategory.TESTS_HYGIENE,
            sandbox_results=_passing_results(),
        )


def test_try_auto_merge_pr_policies_and_ci_states() -> None:
    """Verify Tier/flag guards, CI pending/failure/missing checks, and squash merge."""
    client, gh, _ = _make_client()
    repo = MagicMock()
    gh.get_repo.return_value = repo

    # Disabled flag
    res_disabled = client.try_auto_merge_pr(
        "acme/demo", 10, AutonomyTier.TIER_2_AUTO_MERGE, auto_merge_enabled=False
    )
    assert res_disabled.status == "blocked"
    assert res_disabled.merged is False

    # Non-Tier-2 blocked
    for tier in (AutonomyTier.TIER_1_SAFE_PR, AutonomyTier.TIER_3_HUMAN_APPROVAL):
        res_tier = client.try_auto_merge_pr("acme/demo", 10, tier, auto_merge_enabled=True)
        assert res_tier.status == "blocked"
        assert res_tier.merged is False

    pr = MagicMock()
    pr.draft = False
    pr.merged = False
    pr.state = "open"
    pr.head = SimpleNamespace(sha="abc123")
    repo.get_pull.return_value = pr

    commit = MagicMock()
    repo.get_commit.return_value = commit

    # Zero CI checks configured -> blocked
    commit.get_check_runs.return_value = []
    commit.get_combined_status.return_value = SimpleNamespace(state="pending", total_count=0)
    res_no_ci = client.try_auto_merge_pr(
        "acme/demo", 10, AutonomyTier.TIER_2_AUTO_MERGE, auto_merge_enabled=True
    )
    assert res_no_ci.status == "blocked"
    assert "No CI checks configured" in res_no_ci.reason

    # Pending check run -> pending_ci
    commit.get_check_runs.return_value = [
        SimpleNamespace(name="pytest", status="in_progress", conclusion=None)
    ]
    res_pending = client.try_auto_merge_pr(
        "acme/demo", 10, AutonomyTier.TIER_2_AUTO_MERGE, auto_merge_enabled=True
    )
    assert res_pending.status == "pending_ci"

    # Failed check run -> failed_ci
    commit.get_check_runs.return_value = [
        SimpleNamespace(name="pytest", status="completed", conclusion="failure")
    ]
    res_failed = client.try_auto_merge_pr(
        "acme/demo", 10, AutonomyTier.TIER_2_AUTO_MERGE, auto_merge_enabled=True
    )
    assert res_failed.status == "failed_ci"

    # Passing check run + passing combined status -> squash merge
    commit.get_check_runs.return_value = [
        SimpleNamespace(name="pytest", status="completed", conclusion="success")
    ]
    commit.get_combined_status.return_value = SimpleNamespace(state="success", total_count=1)
    pr.merge.return_value = SimpleNamespace(merged=True)
    res_merged = client.try_auto_merge_pr(
        "acme/demo", 10, AutonomyTier.TIER_2_AUTO_MERGE, auto_merge_enabled=True
    )
    assert res_merged.status == "merged"
    assert res_merged.merged is True
    pr.merge.assert_called_once_with(merge_method="squash")
