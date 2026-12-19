"""GitHub API client powered by PyGithub with allowlist, budget, and CI checks."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from types import TracebackType
from typing import Any

from github import Auth, Github, GithubException

from src.github_tools.models import (
    AutonomyTier,
    AutoMergeResult,
    BudgetExceededError,
    CommitSummary,
    GitHubToolError,
    IssueSummary,
    PullRequestResult,
    RateLimitInfo,
    RepoMetadata,
    RepoNotAllowedError,
    TaskCategory,
    VerificationGateError,
)
from src.github_tools.policy import assert_repo_allowed, assert_safe_branch
from src.guards.budget import BudgetGuard
from src.logging_config import get_logger
from src.sandbox.models import SandboxResult

_LOGGER = get_logger("github_tools.client")
_PASSING_CHECK_CONCLUSIONS: frozenset[str] = frozenset({"success", "neutral", "skipped"})
_FAILING_COMBINED_STATES: frozenset[str] = frozenset({"failure", "error"})
_VALID_REPO_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,49}$")


class GitHubClient:
    """High-level PyGithub wrapper enforcing repository allowlists and tiered autonomy."""

    def __init__(
        self,
        github_token: str,
        allowed_repos: list[str],
        budget_guard: BudgetGuard,
        github_instance: Github | None = None,
        ideas_repo: str | None = None,
    ) -> None:
        self._github_token: str = github_token
        self.allowed_repos: list[str] = list(allowed_repos)
        self.budget_guard: BudgetGuard = budget_guard
        self.ideas_repo: str | None = ideas_repo
        self._newly_created_repos: set[str] = set()
        self._gh: Github = github_instance or Github(auth=Auth.Token(github_token))

    def __enter__(self) -> GitHubClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying PyGithub session."""
        self._gh.close()

    def _get_allowed_repo(self, repo_full_name: str, *, allow_ideas_repo: bool = False) -> Any:
        if allow_ideas_repo and self.ideas_repo:
            if repo_full_name.strip().lower() == self.ideas_repo.strip().lower():
                try:
                    return self._gh.get_repo(repo_full_name)
                except GithubException as exc:
                    raise GitHubToolError(
                        f"Failed to load repository '{repo_full_name}': {exc}"
                    ) from exc
        assert_repo_allowed(repo_full_name, self.allowed_repos)
        try:
            return self._gh.get_repo(repo_full_name)
        except GithubException as exc:
            raise GitHubToolError(f"Failed to load repository '{repo_full_name}': {exc}") from exc

    def check_rate_limit(self) -> RateLimitInfo:
        """Return core GitHub REST API rate limit status."""
        try:
            rate_limit = self._gh.get_rate_limit()
            resources = getattr(rate_limit, "resources", None)
            core = resources.core if resources is not None else rate_limit.core
            reset_iso = core.reset.isoformat() if hasattr(core.reset, "isoformat") else str(core.reset)
            return RateLimitInfo(
                remaining=int(core.remaining),
                limit=int(core.limit),
                reset_iso=reset_iso,
            )
        except GithubException as exc:
            raise GitHubToolError(f"Failed to query GitHub rate limit: {exc}") from exc

    def get_repo_metadata(self, repo_full_name: str) -> RepoMetadata:
        """Fetch repository metadata after verifying allowlist membership."""
        repo = self._get_allowed_repo(repo_full_name)
        return RepoMetadata(
            full_name=str(repo.full_name),
            default_branch=str(repo.default_branch),
            private=bool(repo.private),
            open_issues_count=int(repo.open_issues_count),
            html_url=str(repo.html_url),
        )

    def get_recent_commits(self, repo_full_name: str, limit: int = 10) -> list[CommitSummary]:
        """Return recent commit summaries for an allowlisted repository."""
        repo = self._get_allowed_repo(repo_full_name)
        summaries: list[CommitSummary] = []
        try:
            for commit in repo.get_commits()[:limit]:
                commit_obj = commit.commit
                author_obj = commit_obj.author
                author_name = author_obj.name if author_obj else "unknown"
                date_iso = (
                    author_obj.date.isoformat()
                    if author_obj and getattr(author_obj, "date", None) is not None
                    else ""
                )
                raw_files = getattr(commit, "files", None) or []
                file_names = [str(f.filename) for f in raw_files if getattr(f, "filename", None)]
                summaries.append(
                    CommitSummary(
                        sha=str(commit.sha),
                        message=str(commit_obj.message),
                        author=str(author_name),
                        date_iso=date_iso,
                        files=file_names,
                    )
                )
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to fetch recent commits for '{repo_full_name}': {exc}"
            ) from exc
        return summaries

    def list_ai_ready_issues(
        self,
        repo_full_name: str,
        label: str = "ai-ready",
        limit: int = 20,
    ) -> list[IssueSummary]:
        """List open issues with `label`, explicitly excluding pull requests."""
        repo = self._get_allowed_repo(repo_full_name, allow_ideas_repo=True)
        results: list[IssueSummary] = []
        try:
            for issue in repo.get_issues(state="open", labels=[label]):
                if getattr(issue, "pull_request", None) is not None:
                    continue
                labels = [str(lbl.name) for lbl in (getattr(issue, "labels", None) or [])]
                results.append(
                    IssueSummary(
                        number=int(issue.number),
                        title=str(issue.title),
                        body=str(issue.body or ""),
                        labels=labels,
                        html_url=str(issue.html_url),
                    )
                )
                if len(results) >= limit:
                    break
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to list '{label}' issues for '{repo_full_name}': {exc}"
            ) from exc
        return results

    def comment_on_issue(self, repo_full_name: str, issue_number: int, body: str) -> None:
        """Post a comment on an issue in an allowed repo or configured `ideas_repo`."""
        repo = self._get_allowed_repo(repo_full_name, allow_ideas_repo=True)
        try:
            issue = repo.get_issue(issue_number)
            issue.create_comment(body)
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to comment on issue #{issue_number} in '{repo_full_name}': {exc}"
            ) from exc

    def add_issue_labels(
        self,
        repo_full_name: str,
        issue_number: int,
        labels: list[str],
    ) -> None:
        """Add labels to an issue in an allowed repo or configured `ideas_repo`."""
        if not labels:
            return
        repo = self._get_allowed_repo(repo_full_name, allow_ideas_repo=True)
        try:
            issue = repo.get_issue(issue_number)
            issue.add_to_labels(*labels)
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to add labels to issue #{issue_number} in '{repo_full_name}': {exc}"
            ) from exc

    def get_file_content(self, repo_full_name: str, file_path: str) -> str | None:
        """Fetch UTF-8 file contents via GitHub API, returning None on 404."""
        repo = self._get_allowed_repo(repo_full_name, allow_ideas_repo=True)
        try:
            content_file = repo.get_contents(file_path)
            if isinstance(content_file, list):
                return None
            raw_bytes = getattr(content_file, "decoded_content", None)
            if isinstance(raw_bytes, bytes):
                return raw_bytes.decode("utf-8", errors="replace")
            content_str = getattr(content_file, "content", None)
            return str(content_str) if content_str is not None else None
        except GithubException as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise GitHubToolError(
                f"Failed to fetch '{file_path}' from '{repo_full_name}': {exc}"
            ) from exc

    def open_proposal_issue(
        self,
        repo_full_name: str,
        title: str,
        body: str,
        label: str = "extraction-proposal",
    ) -> tuple[int, str, bool]:
        """Open a deduplicated proposal issue under `label`, returning `(num, url, created)`."""
        repo = self._get_allowed_repo(repo_full_name)
        try:
            for existing in repo.get_issues(state="open", labels=[label]):
                if getattr(existing, "pull_request", None) is not None:
                    continue
                if str(existing.title).strip() == title.strip():
                    return int(existing.number), str(existing.html_url), False

            created = repo.create_issue(title=title, body=body, labels=[label])
            return int(created.number), str(created.html_url), True
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to open proposal issue in '{repo_full_name}': {exc}"
            ) from exc

    def create_repository(
        self,
        name: str,
        description: str,
        private: bool = True,
        allow_repo_creation: bool = False,
    ) -> RepoMetadata:
        """Create a new GitHub repository if explicitly enabled and within daily budget."""
        if not allow_repo_creation:
            raise GitHubToolError(
                "Repository creation is disabled (allow_repo_creation=False)."
            )
        if not _VALID_REPO_NAME_PATTERN.match(name):
            raise ValueError(
                f"Invalid repository name '{name}'; must match '^[a-z0-9][a-z0-9-]{{1,49}}$'."
            )
        if not self.budget_guard.can_create_repo():
            raise BudgetExceededError("Daily repository creation budget exceeded.")

        try:
            created = self._gh.get_user().create_repo(
                name=name,
                description=description,
                private=private,
                auto_init=True,
            )
            self.budget_guard.record_repo(1)
            full_name = str(created.full_name)
            self._newly_created_repos.add(full_name.lower())
            return RepoMetadata(
                full_name=full_name,
                default_branch=str(getattr(created, "default_branch", None) or "main"),
                private=bool(created.private),
                open_issues_count=int(getattr(created, "open_issues_count", 0)),
                html_url=str(created.html_url),
            )
        except GithubException as exc:
            raise GitHubToolError(f"Failed to create repository '{name}': {exc}") from exc

    def open_scaffold_pull_request(
        self,
        repo_full_name: str,
        title: str,
        body: str,
        head_branch: str,
        base_branch: str,
        sandbox_results: list[SandboxResult],
    ) -> PullRequestResult:
        """Open a Tier 3 Draft PR on a repository created during this run."""
        if repo_full_name.strip().lower() not in self._newly_created_repos:
            assert_repo_allowed(repo_full_name, self.allowed_repos)
        assert_safe_branch(head_branch, default_branch=base_branch)
        if not sandbox_results or not all(res.passed for res in sandbox_results):
            raise VerificationGateError(
                "Cannot open scaffold PR without passing Docker sandbox verification results."
            )
        if not self.budget_guard.reserve_pr(1):
            raise BudgetExceededError("PR budget exceeded for this execution run.")
        try:
            repo = self._gh.get_repo(repo_full_name)
            footer = self._build_verification_footer(
                AutonomyTier.TIER_3_HUMAN_APPROVAL,
                TaskCategory.MAINTENANCE_REFACTOR
                if hasattr(TaskCategory, "MAINTENANCE_REFACTOR")
                else TaskCategory.DOCS_SYNC,
                sandbox_results,
            )
            full_body = f"{body.rstrip()}\n\n{footer}" if body.strip() else footer
            pr = repo.create_pull(
                title=title,
                body=full_body,
                head=head_branch,
                base=base_branch,
                draft=True,
            )
            return PullRequestResult(
                number=int(pr.number),
                url=str(pr.html_url),
                branch_name=head_branch,
                base_branch=base_branch,
                draft=True,
                tier=AutonomyTier.TIER_3_HUMAN_APPROVAL,
                created=True,
            )
        except Exception as exc:
            self.budget_guard.release_pr_reservation(1)
            if isinstance(exc, GithubException):
                raise GitHubToolError(
                    f"Failed to open scaffold PR for '{repo_full_name}': {exc}"
                ) from exc
            raise

    @staticmethod
    def _build_verification_footer(
        tier: AutonomyTier,
        task_category: TaskCategory,
        sandbox_results: list[SandboxResult],
    ) -> str:
        lines = [
            "---",
            f"**Autonomy Tier:** `{tier.value}`",
            f"**Task Category:** `{task_category.value}`",
            "**Sandbox Verification:**",
        ]
        for res in sandbox_results:
            cmd_str = " ".join(res.command)
            lines.append(
                f"- `{cmd_str}` -> exit `{res.exit_code}` ({res.duration_seconds:.2f}s)"
            )
        return "\n".join(lines)

    def open_pull_request(
        self,
        repo_full_name: str,
        title: str,
        body: str,
        head_branch: str,
        base_branch: str,
        tier: AutonomyTier,
        task_category: TaskCategory,
        sandbox_results: list[SandboxResult],
    ) -> PullRequestResult:
        """Open a pull request (or reuse an existing open PR for the same head/base)."""
        assert_repo_allowed(repo_full_name, self.allowed_repos)
        assert_safe_branch(head_branch, default_branch=base_branch)

        if not sandbox_results or not all(res.passed for res in sandbox_results):
            raise VerificationGateError(
                "Cannot open PR without passing Docker sandbox verification results."
            )

        repo = self._get_allowed_repo(repo_full_name)
        owner = repo_full_name.split("/", 1)[0]
        head_query = f"{owner}:{head_branch}"

        try:
            existing_prs = list(repo.get_pulls(state="open", head=head_query, base=base_branch))
            if existing_prs:
                existing = existing_prs[0]
                return PullRequestResult(
                    number=int(existing.number),
                    url=str(existing.html_url),
                    branch_name=head_branch,
                    base_branch=base_branch,
                    draft=bool(getattr(existing, "draft", False)),
                    tier=tier,
                    created=False,
                )

            if not self.budget_guard.reserve_pr(1):
                raise BudgetExceededError("PR budget exceeded for this execution run.")

            is_draft = tier == AutonomyTier.TIER_3_HUMAN_APPROVAL
            footer = self._build_verification_footer(tier, task_category, sandbox_results)
            full_body = f"{body.rstrip()}\n\n{footer}" if body.strip() else footer

            try:
                pr = repo.create_pull(
                    title=title,
                    body=full_body,
                    head=head_branch,
                    base=base_branch,
                    draft=is_draft,
                )
            except Exception:
                self.budget_guard.release_pr_reservation(1)
                raise
            _LOGGER.info(
                "github_pr_opened",
                extra={
                    "repo": repo_full_name,
                    "pr_number": int(pr.number),
                    "branch": head_branch,
                    "draft": is_draft,
                    "tier": tier.value,
                },
            )
            return PullRequestResult(
                number=int(pr.number),
                url=str(pr.html_url),
                branch_name=head_branch,
                base_branch=base_branch,
                draft=is_draft,
                tier=tier,
                created=True,
            )
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to open pull request for '{repo_full_name}': {exc}"
            ) from exc

    def try_auto_merge_pr(
        self,
        repo_full_name: str,
        pr_number: int,
        tier: AutonomyTier,
        auto_merge_enabled: bool,
        *,
        max_ci_monitor_seconds: int = 0,
        poll_interval_seconds: float = 15.0,
        sleep_fn: Callable[[float], None] | None = None,
        time_fn: Callable[[], float] | None = None,
    ) -> AutoMergeResult:
        """Squash-merge a Tier 2 PR only when enabled and all CI checks pass (with optional bounded CI polling)."""
        assert_repo_allowed(repo_full_name, self.allowed_repos)

        if not auto_merge_enabled:
            return AutoMergeResult(
                pr_number=pr_number,
                merged=False,
                status="blocked",
                reason="Auto-merge is disabled.",
            )

        if tier != AutonomyTier.TIER_2_AUTO_MERGE:
            return AutoMergeResult(
                pr_number=pr_number,
                merged=False,
                status="blocked",
                reason=f"Autonomy tier '{tier.value}' does not permit auto-merge.",
            )

        repo = self._get_allowed_repo(repo_full_name)
        clock = time_fn or time.monotonic
        sleeper = sleep_fn or time.sleep
        deadline = clock() + max(0, max_ci_monitor_seconds)

        try:
            while True:
                pr = repo.get_pull(pr_number)
                if getattr(pr, "draft", False) or getattr(pr, "merged", False) or pr.state != "open":
                    return AutoMergeResult(
                        pr_number=pr_number,
                        merged=False,
                        status="blocked",
                        reason="Pull request is draft, already merged, or not open.",
                    )

                commit = repo.get_commit(pr.head.sha)
                check_runs = list(commit.get_check_runs())
                combined = commit.get_combined_status()
                combined_state = str(getattr(combined, "state", "")).lower()
                combined_total = int(
                    getattr(combined, "total_count", len(getattr(combined, "statuses", []) or []))
                )

                pending_reason: str | None = None
                for run in check_runs:
                    if str(run.status).lower() != "completed":
                        pending_reason = f"Check run '{run.name}' is still {run.status}."
                        break
                if pending_reason is None and combined_state == "pending" and combined_total > 0:
                    pending_reason = "Commit status checks are still pending."

                if pending_reason is not None:
                    remaining = deadline - clock()
                    if remaining > 0:
                        sleeper(min(poll_interval_seconds, remaining))
                        continue
                    return AutoMergeResult(
                        pr_number=pr_number,
                        merged=False,
                        status="pending_ci",
                        reason=pending_reason,
                    )

                for run in check_runs:
                    conclusion = str(getattr(run, "conclusion", "")).lower()
                    if conclusion not in _PASSING_CHECK_CONCLUSIONS:
                        return AutoMergeResult(
                            pr_number=pr_number,
                            merged=False,
                            status="failed_ci",
                            reason=f"Check run '{run.name}' concluded with '{conclusion}'.",
                        )

                if combined_state in _FAILING_COMBINED_STATES:
                    return AutoMergeResult(
                        pr_number=pr_number,
                        merged=False,
                        status="failed_ci",
                        reason=f"Combined commit status is '{combined_state}'.",
                    )

                has_passing_check_run = bool(check_runs)
                has_passing_combined = combined_state == "success" and combined_total > 0
                if not (has_passing_check_run or has_passing_combined):
                    return AutoMergeResult(
                        pr_number=pr_number,
                        merged=False,
                        status="blocked",
                        reason="No CI checks configured; refusing blind auto-merge",
                    )

                merge_status = pr.merge(merge_method="squash")
                merged = bool(getattr(merge_status, "merged", True))
                if not merged:
                    return AutoMergeResult(
                        pr_number=pr_number,
                        merged=False,
                        status="blocked",
                        reason=str(getattr(merge_status, "message", "GitHub rejected merge.")),
                    )

                _LOGGER.info(
                    "github_pr_auto_merged",
                    extra={"repo": repo_full_name, "pr_number": pr_number},
                )
                return AutoMergeResult(
                    pr_number=pr_number,
                    merged=True,
                    status="merged",
                    reason="All CI checks passed; squash-merged.",
                )
        except GithubException as exc:
            raise GitHubToolError(
                f"Failed to auto-merge PR #{pr_number} for '{repo_full_name}': {exc}"
            ) from exc
