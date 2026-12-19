"""Unit tests for Phase 6 BudgetGuard migration, ideas parser, and repo scaffolder."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypeVar
from unittest.mock import MagicMock

from git import Repo
from pydantic import BaseModel

from src.agent import AgentDependencies, CodeChangeSet, FileEdit
from src.config import Settings
from src.github_tools import GitHubClient, GitWorkspaceManager
from src.github_tools.models import IssueSummary
from src.guards.budget import BudgetGuard
from src.sandbox.models import SandboxResult
from src.scaffolder import (
    IdeaSpec,
    parse_ideas_from_issues,
    parse_ideas_markdown,
    render_template_files,
    scaffold_idea_repo,
)

T = TypeVar("T", bound=BaseModel)


class _BareNewRepoGitManager(GitWorkspaceManager):
    def __init__(self, bare_remote_url: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._bare_remote_url = bare_remote_url

    def init_and_push_new_repo(
        self,
        repo_full_name: str,
        local_dir: Path,
        remote_url: str,
        commit_message: str,
        sandbox_results: list[SandboxResult],
        push: bool = True,
        base_branch: str = "main",
    ) -> Any:
        return super().init_and_push_new_repo(
            repo_full_name=repo_full_name,
            local_dir=local_dir,
            remote_url=self._bare_remote_url,
            commit_message=commit_message,
            sandbox_results=sandbox_results,
            push=push,
            base_branch=base_branch,
        )


def test_budget_guard_migrates_legacy_db_and_enforces_repo_cap(tmp_path: Path) -> None:
    """Migrate older Phase 1 SQLite table lacking `repos_created` and enforce cap."""
    db_file = tmp_path / "legacy_state.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE daily_usage (
            usage_date TEXT PRIMARY KEY,
            prs_opened INTEGER NOT NULL DEFAULT 0,
            tokens_spent INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        "INSERT INTO daily_usage (usage_date, prs_opened, tokens_spent) VALUES ('2026-01-01', 2, 5000)"
    )
    conn.commit()
    conn.close()

    guard = BudgetGuard(max_prs=3, max_tokens=100_000, max_repos=1, db_path=db_file)
    legacy_snap = guard.snapshot(usage_date="2026-01-01")
    assert legacy_snap.prs_opened == 2
    assert legacy_snap.tokens_spent == 5000
    assert legacy_snap.repos_created == 0

    assert guard.can_create_repo() is True
    guard.record_repo(1)
    assert guard.repos_created == 1
    assert guard.can_create_repo() is False


def test_parse_ideas_from_issues_and_markdown() -> None:
    """Parse approved issues and checklist lines while skipping done/unapproved entries."""
    issues = [
        IssueSummary(
            number=1,
            title="Build Invoice API",
            body="repo: invoice-api\nstack: fastapi\nREST endpoints for invoices.",
            labels=["scaffold-approved"],
            html_url="https://github.com/acme/ideas/issues/1",
        ),
        IssueSummary(
            number=2,
            title="Already Done",
            body="repo: old-app",
            labels=["scaffold-approved", "scaffolded"],
            html_url="https://github.com/acme/ideas/issues/2",
        ),
        IssueSummary(
            number=3,
            title="Brainstorm Only",
            body="Just thinking",
            labels=["idea"],
            html_url="https://github.com/acme/ideas/issues/3",
        ),
    ]
    parsed_issues = parse_ideas_from_issues(issues)
    assert len(parsed_issues) == 1
    assert parsed_issues[0].repo_name == "invoice-api"
    assert parsed_issues[0].stack == "fastapi"
    assert parsed_issues[0].source_id == "1"

    md = "\n".join(
        [
            "# Ideas",
            "- [ ] [approved] log-parser (python-cli): Parse structured JSON logs",
            "- [x] [approved] done-ui (nextjs): Already built",
            "- [ ] random brainstorm without approved tag (fastapi): ignore me",
        ]
    )
    parsed_md = parse_ideas_markdown(md)
    assert len(parsed_md) == 1
    assert parsed_md[0].repo_name == "log-parser"
    assert parsed_md[0].stack == "python-cli"


def test_render_templates_for_all_stacks() -> None:
    """Verify fastapi, nextjs, and python-cli template generators produce clean starter files."""
    for stack in ("fastapi", "nextjs", "python-cli"):
        files = render_template_files(
            IdeaSpec(
                source_type="ideas_md",
                source_id="1",
                repo_name=f"demo-{stack}",
                description="Demo app",
                stack=stack,  # type: ignore[arg-type]
                requirements="",
            )
        )
        assert "README.md" in files
        assert ".gitignore" in files
        assert "Dockerfile" in files


def test_scaffold_idea_repo_dry_run_disabled_secret_block_and_happy_path(
    tmp_path: Path,
) -> None:
    """Exercise dry-run, disabled gate, secret block, and bare-repo live creation."""
    bare_dir = tmp_path / "new_remote.git"
    Repo.init(bare_dir, bare=True, initial_branch="main")

    idea = IdeaSpec(
        source_type="issue",
        source_id="9",
        repo_name="smart-cli",
        description="Smart CLI utility",
        stack="python-cli",
        requirements="Add greet helper",
    )

    def _build_deps(
        *,
        allow_create: bool,
        llm_changeset: CodeChangeSet,
    ) -> tuple[AgentDependencies, MagicMock, BudgetGuard]:
        settings = Settings(
            _env_file=None,
            github_opted_in_repos=["acme/demo"],
            ideas_repo="acme/ideas",
            allow_repo_creation=allow_create,
            new_repos_private_by_default=True,
            workspace_dir=tmp_path / "workspaces",
        )
        budget = BudgetGuard(max_prs=3, max_tokens=100_000, max_repos=1)

        gh = MagicMock()
        user_mock = MagicMock()
        user_mock.create_repo.return_value = SimpleNamespace(
            full_name="acme/smart-cli",
            default_branch="main",
            private=True,
            open_issues_count=0,
            html_url="https://github.com/acme/smart-cli",
        )
        gh.get_user.return_value = user_mock
        new_repo_mock = MagicMock()
        new_repo_mock.create_pull.return_value = SimpleNamespace(
            number=1,
            html_url="https://github.com/acme/smart-cli/pull/1",
        )
        ideas_repo_mock = MagicMock()
        ideas_issue_mock = MagicMock()
        ideas_repo_mock.get_issue.return_value = ideas_issue_mock

        def _get_repo(full_name: str) -> MagicMock:
            if full_name == "acme/smart-cli":
                return new_repo_mock
            return ideas_repo_mock

        gh.get_repo.side_effect = _get_repo

        sandbox_runner = MagicMock()
        sandbox_runner.run_verification_suite.return_value = [
            SandboxResult(
                command=["pytest", "-q"],
                image="python:3.12-slim",
                exit_code=0,
                stdout="1 passed\n",
                stderr="",
                duration_seconds=0.2,
            )
        ]

        class _ScriptedLLM:
            def invoke_structured(
                self,
                _sys: str,
                _usr: str,
                _schema: type[T],
                estimated_tokens: int = 2000,
            ) -> tuple[T, int]:
                return llm_changeset, 200  # type: ignore[return-value]

        git_ops = _BareNewRepoGitManager(
            bare_remote_url=str(bare_dir),
            workspace_dir=settings.workspace_dir,
            github_token="ghp_test_token_1234567890abcdef123456",
            allowed_repos=["acme/demo"],
            author_name="Agent",
            author_email="agent@example.com",
        )
        client = GitHubClient(
            github_token="ghp_test_token_1234567890abcdef123456",
            allowed_repos=["acme/demo"],
            budget_guard=budget,
            github_instance=gh,
            ideas_repo="acme/ideas",
        )
        deps = AgentDependencies(
            settings=settings,
            budget_guard=budget,
            sandbox_runner=sandbox_runner,
            git_ops=git_ops,
            github_client=client,
            llm_client=_ScriptedLLM(),
        )
        return deps, gh, budget

    clean_edit = CodeChangeSet(
        commit_message="docs: tailor readme",
        edits=[FileEdit(path="README.md", action="update", content="# Smart CLI\nTailored.\n")],
    )

    # 1. allow_repo_creation=False blocks live creation
    deps_disabled, gh_disabled, _ = _build_deps(allow_create=False, llm_changeset=clean_edit)
    res_disabled = scaffold_idea_repo(idea, deps_disabled, "acme/ideas", dry_run=False)
    assert res_disabled.status == "disabled"
    gh_disabled.get_user.return_value.create_repo.assert_not_called()

    # 2. dry_run=True verifies locally without creating repo
    res_dry = scaffold_idea_repo(idea, deps_disabled, "acme/ideas", dry_run=True)
    assert res_dry.status == "dry_run_passed"
    gh_disabled.get_user.return_value.create_repo.assert_not_called()

    # 3. Secret scanner blocks leaked key
    leaky_edit = CodeChangeSet(
        commit_message="chore: leak",
        edits=[
            FileEdit(
                path="README.md",
                action="update",
                content='KEY = "AIzaSyDummyKeyValue123456789012345"\n',
            )
        ],
    )
    deps_leaky, gh_leaky, _ = _build_deps(allow_create=True, llm_changeset=leaky_edit)
    res_leaky = scaffold_idea_repo(idea, deps_leaky, "acme/ideas", dry_run=False)
    assert res_leaky.status == "blocked_secret"
    gh_leaky.get_user.return_value.create_repo.assert_not_called()

    # 4. Happy path creates private repo (auto_init=True), pushes ai/scaffold-* branch, opens Draft PR
    deps_ok, gh_ok, budget_ok = _build_deps(allow_create=True, llm_changeset=clean_edit)
    res_ok = scaffold_idea_repo(idea, deps_ok, "acme/ideas", dry_run=False)
    assert res_ok.status == "repo_created"
    assert res_ok.repo_url == "https://github.com/acme/smart-cli"
    assert res_ok.pr_url == "https://github.com/acme/smart-cli/pull/1"
    gh_ok.get_user.return_value.create_repo.assert_called_once_with(
        name="smart-cli",
        description="Smart CLI utility",
        private=True,
        auto_init=True,
    )
    pushed_heads = [h.name for h in Repo(bare_dir).heads]
    assert "main" not in pushed_heads
    assert any(h.startswith("ai/scaffold-smart-cli-") for h in pushed_heads)
    ideas_issue = gh_ok.get_repo("acme/ideas").get_issue.return_value
    ideas_issue.add_to_labels.assert_called_once_with("scaffolded")
    ideas_issue.create_comment.assert_called_once()
    assert budget_ok.repos_created == 1


def test_scaffold_github_tool_error_returns_error_not_disabled(tmp_path: Path) -> None:
    """When allow_repo_creation=True, a GitHub/git failure must report status='error', not 'disabled'."""
    from src.github_tools.models import GitHubToolError

    idea = IdeaSpec(
        source_type="ideas_md",
        source_id="1",
        repo_name="fail-cli",
        description="CLI that fails push",
        stack="python-cli",
        requirements="",
    )
    settings = Settings(
        _env_file=None,
        github_opted_in_repos=["acme/demo"],
        ideas_repo="acme/ideas",
        allow_repo_creation=True,
        workspace_dir=tmp_path / "ws",
    )
    sandbox_runner = MagicMock()
    sandbox_runner.run_verification_suite.return_value = [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=0,
            stdout="ok\n",
            stderr="",
            duration_seconds=0.1,
        )
    ]
    gh_client = MagicMock()
    gh_client.create_repository.side_effect = GitHubToolError("push rejected: 403")
    deps = AgentDependencies(
        settings=settings,
        budget_guard=BudgetGuard(max_prs=3, max_tokens=100_000, max_repos=1),
        sandbox_runner=sandbox_runner,
        git_ops=MagicMock(),
        github_client=gh_client,
        llm_client=MagicMock(),
    )
    res = scaffold_idea_repo(idea, deps, "acme/ideas", dry_run=False)
    assert res.status == "error"
    assert "403" in res.reason
