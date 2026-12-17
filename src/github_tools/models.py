"""Data models, enums, and typed exceptions for Phase 3 GitHub tooling."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from src.guards.secret_scanner import SecretFinding


class AutonomyTier(str, Enum):
    """Autonomy classification governing PR creation and auto-merge eligibility."""

    TIER_1_SAFE_PR = "tier_1_safe_pr"
    TIER_2_AUTO_MERGE = "tier_2_auto_merge"
    TIER_3_HUMAN_APPROVAL = "tier_3_human_approval"


class TaskCategory(str, Enum):
    """High-level maintenance task categories."""

    DOCS_SYNC = "docs_sync"
    FORMATTING = "formatting"
    TESTS_HYGIENE = "tests_hygiene"
    DEPENDENCY_UPDATE = "dependency_update"
    ISSUE_TO_CODE = "issue_to_code"
    REFACTOR = "refactor"
    SECURITY_PATCH = "security_patch"
    BUG_FIX = "bug_fix"
    RELIABILITY_IMPROVEMENT = "reliability_improvement"
    PERFORMANCE_OPTIMIZATION = "performance_optimization"
    MAINTAINABILITY_REFACTOR = "maintainability_refactor"
    OBSERVABILITY_IMPROVEMENT = "observability_improvement"
    CONFIGURATION_CLEANUP = "configuration_cleanup"
    ARCHITECTURE_PROPOSAL = "architecture_proposal"
    MODULE_EXTRACTION = "module_extraction"


@dataclass(frozen=True)
class DiffStats:
    """Summary of changed files and line counts for a candidate patch."""

    files: list[str]
    insertions: int
    deletions: int

    @property
    def total_lines(self) -> int:
        """Return total added plus deleted lines."""
        return self.insertions + self.deletions


@dataclass(frozen=True)
class CommitPushResult:
    """Result returned after committing and optionally pushing a feature branch."""

    repo_full_name: str
    branch_name: str
    commit_sha: str
    changed_files: list[str]
    pushed: bool


@dataclass(frozen=True)
class RepoMetadata:
    """Basic metadata for an opted-in GitHub repository."""

    full_name: str
    default_branch: str
    private: bool
    open_issues_count: int
    html_url: str


@dataclass(frozen=True)
class CommitSummary:
    """Summary of a recent commit on a repository."""

    sha: str
    message: str
    author: str
    date_iso: str
    files: list[str]


@dataclass(frozen=True)
class IssueSummary:
    """Summary of an open GitHub issue eligible for agent triage."""

    number: int
    title: str
    body: str
    labels: list[str]
    html_url: str


@dataclass(frozen=True)
class PullRequestResult:
    """Outcome of opening or reusing a pull request."""

    number: int
    url: str
    branch_name: str
    base_branch: str
    draft: bool
    tier: AutonomyTier
    created: bool


@dataclass(frozen=True)
class AutoMergeResult:
    """Outcome of an automated merge attempt on a Tier 2 pull request."""

    pr_number: int
    merged: bool
    status: Literal["merged", "skipped", "pending_ci", "failed_ci", "blocked"]
    reason: str


@dataclass(frozen=True)
class RateLimitInfo:
    """GitHub core REST API rate limit snapshot."""

    remaining: int
    limit: int
    reset_iso: str


class GitHubToolError(Exception):
    """Base exception for Phase 3 GitHub and Git workspace operations."""


class RepoNotAllowedError(GitHubToolError):
    """Raised when attempting to access a repository outside the allowlist."""


class ProtectedBranchError(GitHubToolError):
    """Raised when attempting to operate on a protected or non-feature branch."""


class VerificationGateError(GitHubToolError):
    """Raised when sandbox verification is missing or failed before commit/push/PR."""


class SecretDetectedError(GitHubToolError):
    """Raised when secret_scanner detects secrets in staged/changed files."""

    def __init__(
        self,
        findings: list[SecretFinding],
        message: str | None = None,
    ) -> None:
        self.findings: list[SecretFinding] = list(findings)
        summary = ", ".join(
            f"{item.rule_id}@{item.file_path}:{item.line_number}" for item in self.findings
        )
        detail = message or f"Secret scan failed ({len(self.findings)} finding(s)): {summary}"
        super().__init__(detail)


class BudgetExceededError(GitHubToolError):
    """Raised when an operation would exceed the run's PR budget."""
