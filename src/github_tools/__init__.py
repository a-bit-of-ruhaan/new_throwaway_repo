"""GitHub API and Git workspace automation package (Phase 3)."""

from src.github_tools.client import GitHubClient
from src.github_tools.git_ops import GitWorkspaceManager
from src.github_tools.preflight import check_repo_permissions
from src.github_tools.models import (
    AutonomyTier,
    AutoMergeResult,
    BudgetExceededError,
    CommitPushResult,
    CommitSummary,
    DiffStats,
    GitHubToolError,
    IssueSummary,
    ProtectedBranchError,
    PullRequestResult,
    RateLimitInfo,
    RepoMetadata,
    RepoNotAllowedError,
    SecretDetectedError,
    TaskCategory,
    VerificationGateError,
)
from src.github_tools.policy import (
    PROTECTED_BRANCH_NAMES,
    SENSITIVE_PATH_PREFIXES,
    assert_repo_allowed,
    assert_safe_branch,
    build_feature_branch_name,
    is_protected_branch,
    resolve_autonomy_tier,
)

__all__ = [
    "AutonomyTier",
    "AutoMergeResult",
    "BudgetExceededError",
    "CommitPushResult",
    "CommitSummary",
    "DiffStats",
    "GitHubClient",
    "GitHubToolError",
    "GitWorkspaceManager",
    "IssueSummary",
    "PROTECTED_BRANCH_NAMES",
    "ProtectedBranchError",
    "PullRequestResult",
    "RateLimitInfo",
    "RepoMetadata",
    "RepoNotAllowedError",
    "SENSITIVE_PATH_PREFIXES",
    "SecretDetectedError",
    "TaskCategory",
    "VerificationGateError",
    "assert_repo_allowed",
    "assert_safe_branch",
    "build_feature_branch_name",
    "check_repo_permissions",
    "is_protected_branch",
    "resolve_autonomy_tier",
]
