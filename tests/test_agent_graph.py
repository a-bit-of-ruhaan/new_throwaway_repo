"""End-to-end mocked-LLM and bare-repo LangGraph tests for Phase 4."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypeVar
from unittest.mock import MagicMock

import pytest
from git import Actor, Repo
from pydantic import BaseModel

from src.agent import (
    AgentDependencies,
    CodeChangeSet,
    FileEdit,
    GeminiLLMClient,
    MaintenancePlan,
    run_repo_maintenance,
)
from src.config import Settings
from src.github_tools import (
    GitHubClient,
    GitWorkspaceManager,
    RepoMetadata,
)
from src.guards import BudgetGuard
from src.main import main as cli_main
from src.sandbox.models import SandboxResult

T = TypeVar("T", bound=BaseModel)


class _BareRepoGitManager(GitWorkspaceManager):
    """GitWorkspaceManager redirecting clone_or_refresh to a local bare repo URL."""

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


class _FakeLLMClient:
    """Deterministic StructuredLLMClient scripted via queued responses."""

    def __init__(
        self,
        budget_guard: BudgetGuard,
        responses: list[BaseModel | Callable[[str, str], BaseModel]],
        tokens_per_call: int = 500,
    ) -> None:
        self.budget_guard = budget_guard
        self._responses = list(responses)
        self._tokens_per_call = tokens_per_call
        self.calls: list[tuple[type[BaseModel], str, str]] = []

    def invoke_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        estimated_tokens: int = 2000,
    ) -> tuple[T, int]:
        from src.github_tools.models import BudgetExceededError

        if not self.budget_guard.can_spend_tokens(estimated_tokens):
            raise BudgetExceededError("Token budget exhausted")

        self.calls.append((schema, system_prompt, user_prompt))
        item = self._responses.pop(0)
        parsed = item(system_prompt, user_prompt) if callable(item) else item
        assert isinstance(parsed, schema)
        self.budget_guard.record_tokens(self._tokens_per_call)
        return parsed, self._tokens_per_call


def _setup_bare_python_repo(tmp_path: Path) -> Path:
    bare_dir = tmp_path / "remote.git"
    Repo.init(bare_dir, bare=True, initial_branch="main")

    seed_dir = tmp_path / "seed"
    seed = Repo.init(seed_dir, initial_branch="main")
    (seed_dir / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    (seed_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
    (seed_dir / "src").mkdir()
    (seed_dir / "src" / "utils.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (seed_dir / "tests").mkdir()
    (seed_dir / "tests" / "test_utils.py").write_text(
        "from src.utils import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    seed.index.add(
        ["pyproject.toml", "README.md", "src/utils.py", "tests/test_utils.py"]
    )
    author = Actor("Seed", "seed@example.com")
    seed.index.commit("Initial python repo", author=author, committer=author)
    seed.create_remote("origin", str(bare_dir))
    seed.git.push("--set-upstream", "origin", "main")
    return bare_dir


def _make_mock_github_client(budget_guard: BudgetGuard) -> GitHubClient:
    gh = MagicMock()
    repo_mock = MagicMock()
    repo_mock.full_name = "acme/demo"
    repo_mock.default_branch = "main"
    repo_mock.private = False
    repo_mock.open_issues_count = 0
    repo_mock.html_url = "https://github.com/acme/demo"
    repo_mock.get_commits.return_value = []
    repo_mock.get_pulls.return_value = []
    repo_mock.create_pull.return_value = SimpleNamespace(
        number=42,
        html_url="https://github.com/acme/demo/pull/42",
    )
    gh.get_repo.return_value = repo_mock
    return GitHubClient(
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        budget_guard=budget_guard,
        github_instance=gh,
    )


def _make_deps(
    tmp_path: Path,
    bare_dir: Path,
    llm_responses: list[BaseModel | Callable[[str, str], BaseModel]],
    sandbox_side_effect: list[list[SandboxResult]],
    *,
    max_prs: int = 3,
    max_tokens: int = 100_000,
    max_retries: int = 3,
) -> tuple[AgentDependencies, _FakeLLMClient, MagicMock]:
    settings = Settings(
        _env_file=None,
        github_opted_in_repos=["acme/demo"],
        workspace_dir=tmp_path / "workspaces",
        max_prs_per_run=max_prs,
        max_tokens_per_run=max_tokens,
        agent_max_retries=max_retries,
    )
    budget = BudgetGuard(max_prs=max_prs, max_tokens=max_tokens)
    sandbox_runner = MagicMock()
    sandbox_runner.run_verification_suite.side_effect = sandbox_side_effect

    git_ops = _BareRepoGitManager(
        bare_remote_url=str(bare_dir),
        workspace_dir=settings.workspace_dir,
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        author_name=settings.git_author_name,
        author_email=settings.git_author_email,
    )
    github_client = _make_mock_github_client(budget)
    llm_client = _FakeLLMClient(budget_guard=budget, responses=llm_responses)

    deps = AgentDependencies(
        settings=settings,
        budget_guard=budget,
        sandbox_runner=sandbox_runner,
        git_ops=git_ops,
        github_client=github_client,
        llm_client=llm_client,
    )
    return deps, llm_client, sandbox_runner


def _passing_sandbox() -> list[SandboxResult]:
    return [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=0,
            stdout="2 passed\n",
            stderr="",
            duration_seconds=0.3,
        )
    ]


def _failing_sandbox(stderr: str = "AssertionError: assert 4 == 5") -> list[SandboxResult]:
    return [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=1,
            stdout="",
            stderr=stderr,
            duration_seconds=0.2,
        )
    ]


def test_graph_happy_path_pushes_to_bare_remote_and_opens_pr(tmp_path: Path) -> None:
    """Happy path: inspect -> plan -> branch -> code -> sandbox -> scan -> push -> PR."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=True,
        task_category="docs_sync",
        task_slug="sync-readme-docs",
        title="docs: clarify add helper usage in README",
        rationale="README lacks usage note for add()",
        target_files=["README.md"],
        pr_summary="Clarified README documentation.",
    )
    changeset = CodeChangeSet(
        commit_message="docs: update README usage section",
        edits=[
            FileEdit(
                path="README.md",
                action="update",
                content="# Demo\n\nProvides `src.utils.add(a, b)`.\n",
            )
        ],
    )
    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan, changeset],
        sandbox_side_effect=[_passing_sandbox()],
    )

    summary = run_repo_maintenance(deps, "acme/demo")

    assert summary.status == "pr_opened"
    assert summary.pr_number == 42
    assert summary.pr_url == "https://github.com/acme/demo/pull/42"
    assert summary.branch_name is not None
    assert summary.branch_name.startswith("ai/sync-readme-docs-")
    assert summary.attempts == 1
    assert summary.tokens_spent == 1000
    assert summary.branch_name in [h.name for h in Repo(bare_dir).heads]


def test_graph_noop_path_skips_commits_and_prs(tmp_path: Path) -> None:
    """Planner should_act=False ends cleanly with status='no_action'."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=False,
        skip_reason="Repository docs and tests are already up to date.",
        task_category="docs_sync",
        task_slug="noop",
        title="noop",
        rationale="nothing needed",
        target_files=[],
        pr_summary="",
    )
    deps, _, sandbox_runner = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan],
        sandbox_side_effect=[],
    )

    summary = run_repo_maintenance(deps, "acme/demo")

    assert summary.status == "no_action"
    assert summary.pr_number is None
    assert summary.attempts == 0
    sandbox_runner.run_verification_suite.assert_not_called()
    assert [h.name for h in Repo(bare_dir).heads] == ["main"]


def test_graph_self_healing_retry_succeeds_on_second_attempt(tmp_path: Path) -> None:
    """Sandbox failure on attempt 1 feeds error into attempt 2 and opens PR."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=True,
        task_category="tests_hygiene",
        task_slug="add-utils-tests",
        title="test: add negative number coverage for add()",
        rationale="Cover negative integer addition",
        target_files=["tests/test_utils.py"],
        pr_summary="Added extra unit test.",
    )
    bad_changeset = CodeChangeSet(
        commit_message="test: add negative test",
        edits=[
            FileEdit(
                path="tests/test_utils.py",
                action="update",
                content="from src.utils import add\n\ndef test_neg():\n    assert add(-1, 1) == 99\n",
            )
        ],
    )

    def _fixed_changeset_builder(_sys: str, user_prompt: str) -> CodeChangeSet:
        assert "AssertionError: assert 0 == 99" in user_prompt
        return CodeChangeSet(
            commit_message="test: fix negative test assertion",
            edits=[
                FileEdit(
                    path="tests/test_utils.py",
                    action="update",
                    content="from src.utils import add\n\ndef test_neg():\n    assert add(-1, 1) == 0\n",
                )
            ],
        )

    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan, bad_changeset, _fixed_changeset_builder],
        sandbox_side_effect=[
            _failing_sandbox("AssertionError: assert 0 == 99"),
            _passing_sandbox(),
        ],
        max_retries=3,
    )

    summary = run_repo_maintenance(deps, "acme/demo", requested_task="tests_hygiene")

    assert summary.status == "pr_opened"
    assert summary.attempts == 2
    assert summary.pr_number == 42


def test_graph_retry_exhaustion_leaves_clean_tree(tmp_path: Path) -> None:
    """Exhausting max_retries returns failed_verification with clean tree and no PR."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=True,
        task_category="tests_hygiene",
        task_slug="failing-tests",
        title="test: add test",
        rationale="Add test",
        target_files=["tests/test_utils.py"],
        pr_summary="Add test",
    )
    bad = CodeChangeSet(
        commit_message="test: broken",
        edits=[
            FileEdit(
                path="tests/test_utils.py",
                action="update",
                content="assert False\n",
            )
        ],
    )
    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan, bad, bad],
        sandbox_side_effect=[_failing_sandbox(), _failing_sandbox()],
        max_retries=2,
    )

    summary = run_repo_maintenance(deps, "acme/demo")

    assert summary.status == "failed_verification"
    assert summary.attempts == 2
    assert summary.pr_number is None
    assert [h.name for h in Repo(bare_dir).heads] == ["main"]
    repo_path = deps.git_ops.get_repo_path("acme/demo")
    assert deps.git_ops.get_changed_files(repo_path) == []


def test_graph_secret_scan_blocks_and_resets_tree(tmp_path: Path) -> None:
    """Generated secret key is blocked by secret_scan before commit/push/PR."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=True,
        task_category="docs_sync",
        task_slug="secret-leak",
        title="docs: update readme",
        rationale="Add example",
        target_files=["README.md"],
        pr_summary="Updated README",
    )
    leaky = CodeChangeSet(
        commit_message="docs: add example",
        edits=[
            FileEdit(
                path="README.md",
                action="update",
                content='API_KEY = "AIzaSyDummyKeyValue123456789012345"\n',
            )
        ],
    )
    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan, leaky],
        sandbox_side_effect=[_passing_sandbox()],
    )

    summary = run_repo_maintenance(deps, "acme/demo")

    assert summary.status == "blocked_secret"
    assert summary.pr_number is None
    assert [h.name for h in Repo(bare_dir).heads] == ["main"]
    repo_path = deps.git_ops.get_repo_path("acme/demo")
    assert deps.git_ops.get_changed_files(repo_path) == []


def test_graph_dry_run_skips_push_and_pr(tmp_path: Path) -> None:
    """Dry-run completes sandbox and secret scan without pushing or opening PR."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    plan = MaintenancePlan(
        should_act=True,
        task_category="docs_sync",
        task_slug="dry-run-docs",
        title="docs: improve readme",
        rationale="Improve docs",
        target_files=["README.md"],
        pr_summary="Improved docs",
    )
    changeset = CodeChangeSet(
        commit_message="docs: improve readme",
        edits=[
            FileEdit(
                path="README.md",
                action="update",
                content="# Demo\nDry run content.\n",
            )
        ],
    )
    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[plan, changeset],
        sandbox_side_effect=[_passing_sandbox()],
    )

    summary = run_repo_maintenance(deps, "acme/demo", dry_run=True)

    assert summary.status == "dry_run_passed"
    assert summary.pr_number is None
    assert [h.name for h in Repo(bare_dir).heads] == ["main"]


def test_graph_budget_exceeded_exits_cleanly(tmp_path: Path) -> None:
    """Token budget exhaustion stops cleanly with status='budget_exceeded'."""
    bare_dir = _setup_bare_python_repo(tmp_path)
    deps, _, _ = _make_deps(
        tmp_path,
        bare_dir,
        llm_responses=[],
        sandbox_side_effect=[],
        max_tokens=1000,
    )

    summary = run_repo_maintenance(deps, "acme/demo")

    assert summary.status == "budget_exceeded"
    assert summary.pr_number is None


def test_gemini_llm_client_omits_temperature_and_tracks_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Gemini 4 rule: temperature is NOT passed and token usage is recorded."""
    captured_init: dict[str, Any] = {}

    class _DummyChat:
        def __init__(self, **kwargs: Any) -> None:
            captured_init.update(kwargs)

        def with_structured_output(self, schema: type[BaseModel], include_raw: bool = True) -> Any:
            assert include_raw is True

            class _Runner:
                def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                    return {
                        "parsed": MaintenancePlan(
                            should_act=False,
                            skip_reason="ok",
                            task_category="docs_sync",
                            task_slug="noop",
                            title="noop",
                            rationale="noop",
                            target_files=[],
                            pr_summary="",
                        ),
                        "raw": SimpleNamespace(usage_metadata={"total_tokens": 321}),
                        "parsing_error": None,
                    }

            return _Runner()

    monkeypatch.setattr("src.agent.llm.ChatGoogleGenerativeAI", _DummyChat)
    budget = BudgetGuard(max_prs=2, max_tokens=1000)
    client = GeminiLLMClient(api_key="fake-key", model="gemini-4-hydrogen", budget_guard=budget)

    assert "temperature" not in captured_init
    assert captured_init["model"] == "gemini-4-hydrogen"
    assert captured_init["timeout"] == 120
    assert captured_init["max_retries"] == 1

    parsed, tokens = client.invoke_structured("sys", "usr", MaintenancePlan, estimated_tokens=100)
    assert parsed.should_act is False
    assert tokens == 321
    assert budget.tokens_spent == 321


def test_code_changeset_clamps_long_commit_subject_and_rejects_multiline() -> None:
    """Long single-line commit subjects clamp to 72 chars; multiline/empty subjects fail."""
    long_subject = "feat: " + ("x" * 90)
    changeset = CodeChangeSet(
        commit_message=long_subject,
        edits=[FileEdit(path="README.md", action="update", content="# ok\n")],
    )
    assert len(changeset.commit_message) == 72

    with pytest.raises(ValueError):
        CodeChangeSet(
            commit_message="line 1\nline 2",
            edits=[FileEdit(path="README.md", action="update", content="# ok\n")],
        )


def test_cli_check_runs_cleanly(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify `python -m src.main --check` runs config/budget/docker check and exits 0."""
    monkeypatch.setattr(
        "src.main.get_settings",
        lambda: Settings(_env_file=None),
    )
    monkeypatch.setattr("src.main.DockerSandboxRunner.health_check", lambda _self: False)

    rc = cli_main(["--check"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "Config OK" in captured.out
    assert "docker_healthy=False" in captured.out
