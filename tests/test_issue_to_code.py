"""Tests for Phase 6 Issue-to-Code and Dependency Update LangGraph workflows."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypeVar
from unittest.mock import MagicMock

from git import Actor, Repo
from pydantic import BaseModel

from src.agent import (
    AgentDependencies,
    CodeChangeSet,
    FileEdit,
    MaintenancePlan,
    run_repo_maintenance,
)
from src.config import Settings
from src.github_tools import GitHubClient, GitWorkspaceManager
from src.guards.budget import BudgetGuard
from src.sandbox.models import SandboxResult

T = TypeVar("T", bound=BaseModel)


class _BareRepoGitManager(GitWorkspaceManager):
    def __init__(self, bare_remote_url: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._bare_remote_url = bare_remote_url

    def clone_or_refresh(
        self,
        repo_full_name: str,
        remote_url: str | None = None,
        base_branch: str | None = None,
    ) -> Path:
        return super().clone_or_refresh(
            repo_full_name,
            remote_url=remote_url or self._bare_remote_url,
            base_branch=base_branch,
        )


class _FakeLLM:
    def __init__(self, budget: BudgetGuard, responses: list[BaseModel]) -> None:
        self.budget = budget
        self.responses = list(responses)
        self.call_count = 0

    def invoke_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        estimated_tokens: int = 2000,
    ) -> tuple[T, int]:
        self.call_count += 1
        item = self.responses.pop(0)
        assert isinstance(item, schema)
        self.budget.record_tokens(400)
        return item, 400


def _setup_bare_repo(tmp_path: Path, *, with_requirements: bool = True) -> Path:
    bare_dir = tmp_path / "remote.git"
    Repo.init(bare_dir, bare=True, initial_branch="main")
    seed_dir = tmp_path / "seed"
    seed = Repo.init(seed_dir, initial_branch="main")
    (seed_dir / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    (seed_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
    (seed_dir / "src").mkdir()
    (seed_dir / "src" / "math_ops.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b\n",
        encoding="utf-8",
    )
    (seed_dir / "tests").mkdir()
    (seed_dir / "tests" / "test_math.py").write_text(
        "from src.math_ops import mul\n\ndef test_mul(): assert mul(2, 3) == 6\n",
        encoding="utf-8",
    )
    files = ["pyproject.toml", "README.md", "src/math_ops.py", "tests/test_math.py"]
    if with_requirements:
        (seed_dir / "requirements.txt").write_text("requests==2.31.0\n", encoding="utf-8")
        files.append("requirements.txt")
    seed.index.add(files)
    author = Actor("Seed", "seed@example.com")
    seed.index.commit("Initial commit", author=author, committer=author)
    seed.create_remote("origin", str(bare_dir))
    seed.git.push("--set-upstream", "origin", "main")
    return bare_dir


def _make_deps(
    tmp_path: Path,
    bare_dir: Path,
    issues: list[Any],
    llm_responses: list[BaseModel],
) -> tuple[AgentDependencies, _FakeLLM, MagicMock]:
    settings = Settings(
        _env_file=None,
        github_opted_in_repos=["acme/demo"],
        workspace_dir=tmp_path / "workspaces",
        enable_osv_check=False,
        auto_merge_tier_2=True,
    )
    budget = BudgetGuard(max_prs=3, max_tokens=100_000)

    gh = MagicMock()
    repo_mock = MagicMock()
    repo_mock.full_name = "acme/demo"
    repo_mock.default_branch = "main"
    repo_mock.private = False
    repo_mock.open_issues_count = len(issues)
    repo_mock.html_url = "https://github.com/acme/demo"
    repo_mock.get_commits.return_value = []
    repo_mock.get_issues.return_value = issues
    repo_mock.get_pulls.return_value = []
    repo_mock.create_pull.return_value = SimpleNamespace(
        number=55,
        html_url="https://github.com/acme/demo/pull/55",
    )
    issue_obj = MagicMock()
    repo_mock.get_issue.return_value = issue_obj
    gh.get_repo.return_value = repo_mock

    sandbox_runner = MagicMock()
    sandbox_runner.run_verification_suite.return_value = [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=0,
            stdout="2 passed\n",
            stderr="",
            duration_seconds=0.3,
        )
    ]

    git_ops = _BareRepoGitManager(
        bare_remote_url=str(bare_dir),
        workspace_dir=settings.workspace_dir,
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        author_name="Agent",
        author_email="agent@example.com",
    )
    github_client = GitHubClient(
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        budget_guard=budget,
        github_instance=gh,
    )
    llm = _FakeLLM(budget, llm_responses)
    deps = AgentDependencies(
        settings=settings,
        budget_guard=budget,
        sandbox_runner=sandbox_runner,
        git_ops=git_ops,
        github_client=github_client,
        llm_client=llm,
    )
    return deps, llm, repo_mock


def test_issue_to_code_opens_tier3_draft_pr_and_comments_on_issue(tmp_path: Path) -> None:
    """ai-ready issue workflow creates a Tier 3 Draft PR with Closes #N and comments."""
    bare_dir = _setup_bare_repo(tmp_path)
    issue = SimpleNamespace(
        number=17,
        title="Add divide helper",
        body="Please add divide(a, b) with zero check.",
        labels=[SimpleNamespace(name="ai-ready")],
        html_url="https://github.com/acme/demo/issues/17",
        pull_request=None,
    )
    plan = MaintenancePlan(
        should_act=True,
        task_category="issue_to_code",
        task_slug="add-divide-helper",
        title="feat: implement divide helper for issue #17",
        rationale="Implements issue #17",
        target_files=["src/math_ops.py", "tests/test_math.py"],
        pr_summary="Added `divide(a, b)` with unit test.",
        issue_number=17,
    )
    changeset = CodeChangeSet(
        commit_message="feat: add divide helper",
        edits=[
            FileEdit(
                path="src/math_ops.py",
                action="update",
                content="def mul(a: int, b: int) -> int:\n    return a * b\n\ndef divide(a: float, b: float) -> float:\n    if b == 0:\n        raise ValueError('zero')\n    return a / b\n",
            )
        ],
    )
    deps, _, repo_mock = _make_deps(tmp_path, bare_dir, [issue], [plan, changeset])

    summary = run_repo_maintenance(deps, "acme/demo", requested_task="issue_to_code")

    assert summary.status == "pr_opened"
    assert summary.draft is True
    assert summary.issue_number == 17
    create_kwargs = repo_mock.create_pull.call_args.kwargs
    assert create_kwargs["draft"] is True
    assert "Closes #17" in create_kwargs["body"]
    repo_mock.get_issue.assert_called_with(17)
    repo_mock.get_issue.return_value.create_comment.assert_called_once()
    assert "https://github.com/acme/demo/pull/55" in (
        repo_mock.get_issue.return_value.create_comment.call_args.args[0]
    )


def test_issue_to_code_returns_no_action_with_zero_llm_calls_when_no_issues(
    tmp_path: Path,
) -> None:
    """Short-circuit cleanly without invoking LLM when no ai-ready issues exist."""
    bare_dir = _setup_bare_repo(tmp_path)
    deps, llm, _ = _make_deps(tmp_path, bare_dir, [], [])

    summary = run_repo_maintenance(deps, "acme/demo", requested_task="issue_to_code")

    assert summary.status == "no_action"
    assert llm.call_count == 0


def test_dependency_update_always_opens_tier3_draft_pr_never_auto_merges(
    tmp_path: Path,
) -> None:
    """Dependency updates always resolve to Tier 3 Draft PR and skip auto-merge."""
    bare_dir = _setup_bare_repo(tmp_path, with_requirements=True)
    plan = MaintenancePlan(
        should_act=True,
        task_category="dependency_update",
        task_slug="bump-requests",
        title="chore(deps): bump requests to 2.32.0",
        rationale="Patch security advisory",
        target_files=["requirements.txt"],
        pr_summary="Updated requests pin to 2.32.0.",
    )
    changeset = CodeChangeSet(
        commit_message="chore(deps): bump requests to 2.32.0",
        edits=[
            FileEdit(
                path="requirements.txt",
                action="update",
                content="requests==2.32.0\n",
            )
        ],
    )
    deps, _, repo_mock = _make_deps(tmp_path, bare_dir, [], [plan, changeset])

    summary = run_repo_maintenance(deps, "acme/demo", requested_task="dependency_update")

    assert summary.status == "pr_opened"
    assert summary.draft is True
    assert repo_mock.create_pull.call_args.kwargs["draft"] is True
    repo_mock.get_pull.return_value.merge.assert_not_called()
