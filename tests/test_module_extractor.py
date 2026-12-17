"""Unit tests for Phase 6 module extraction detector, proposal issues, and Discord embeds."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypeVar
from unittest.mock import MagicMock

import httpx
from pydantic import BaseModel

from src.agent import AgentDependencies
from src.config import Settings
from src.github_tools import GitHubClient, GitWorkspaceManager
from src.guards.budget import BudgetGuard
from src.notifications import DiscordNotifier
from src.scaffolder import (
    ExtractionProposalResult,
    ExtractionProposalSchema,
    ScaffoldResult,
    find_extraction_candidates,
    propose_module_extraction,
)

T = TypeVar("T", bound=BaseModel)


def test_find_extraction_candidates_filters_tests_and_tiny_folders(tmp_path: Path) -> None:
    """Detect reusable src/api_client (>=3 files, >=120 lines) and ignore tests/tiny dirs."""
    api_dir = tmp_path / "src" / "api_client"
    api_dir.mkdir(parents=True)
    (api_dir / "__init__.py").write_text("from .client import Client\n", encoding="utf-8")
    (api_dir / "client.py").write_text("\n".join(f"line_{i} = {i}" for i in range(70)), encoding="utf-8")
    (api_dir / "retry.py").write_text("\n".join(f"retry_{i} = {i}" for i in range(60)), encoding="utf-8")

    tiny_dir = tmp_path / "src" / "tiny"
    tiny_dir.mkdir(parents=True)
    (tiny_dir / "__init__.py").write_text("x = 1\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    for idx in range(4):
        (tests_dir / f"test_{idx}.py").write_text("\n".join("assert True" for _ in range(50)), encoding="utf-8")

    candidates = find_extraction_candidates(tmp_path)
    assert len(candidates) == 1
    assert candidates[0].folder_path == "src/api_client"
    assert candidates[0].file_count == 3
    assert candidates[0].total_lines >= 120


def test_propose_module_extraction_deduplicates_and_respects_dry_run(
    tmp_path: Path,
) -> None:
    """Open proposal issue once, deduplicate second call, and skip creation on dry-run."""
    api_dir = tmp_path / "src" / "api_client"
    api_dir.mkdir(parents=True)
    (api_dir / "__init__.py").write_text("from .client import Client\n", encoding="utf-8")
    (api_dir / "client.py").write_text("\n".join(f"c_{i} = {i}" for i in range(70)), encoding="utf-8")
    (api_dir / "auth.py").write_text("\n".join(f"a_{i} = {i}" for i in range(60)), encoding="utf-8")

    settings = Settings(_env_file=None, github_opted_in_repos=["acme/demo"])
    budget = BudgetGuard()

    gh = MagicMock()
    repo_mock = MagicMock()
    gh.get_repo.return_value = repo_mock

    # First call: no existing open proposal -> creates issue
    # Second call: matching open proposal exists -> returns already_proposed
    open_issues_seq: list[list[Any]] = [
        [],
        [
            SimpleNamespace(
                number=99,
                title="[Extraction Proposal] Extract `src/api_client` into `acme-api-client`",
                html_url="https://github.com/acme/demo/issues/99",
                pull_request=None,
            )
        ],
    ]
    repo_mock.get_issues.side_effect = open_issues_seq
    repo_mock.create_issue.return_value = SimpleNamespace(
        number=99,
        html_url="https://github.com/acme/demo/issues/99",
    )

    class _FakeLLM:
        def invoke_structured(
            self,
            _sys: str,
            _usr: str,
            _schema: type[T],
            estimated_tokens: int = 2000,
        ) -> tuple[T, int]:
            return (
                ExtractionProposalSchema(
                    should_propose=True,
                    folder_path="src/api_client",
                    proposed_repo_name="acme-api-client",
                    rationale="Reusable HTTP client across services.",
                    public_interface="Client, RetryPolicy",
                    migration_steps=["Extract package", "Publish to PyPI"],
                ),  # type: ignore[return-value]
                300,
            )

    deps = AgentDependencies(
        settings=settings,
        budget_guard=budget,
        sandbox_runner=MagicMock(),
        git_ops=GitWorkspaceManager(
            workspace_dir=tmp_path / "ws",
            github_token="ghp_test_token_1234567890abcdef123456",
            allowed_repos=["acme/demo"],
            author_name="Agent",
            author_email="agent@example.com",
        ),
        github_client=GitHubClient(
            github_token="ghp_test_token_1234567890abcdef123456",
            allowed_repos=["acme/demo"],
            budget_guard=budget,
            github_instance=gh,
        ),
        llm_client=_FakeLLM(),
    )

    dry_res = propose_module_extraction("acme/demo", tmp_path, deps, dry_run=True)
    assert dry_res.status == "dry_run_proposal"
    repo_mock.create_issue.assert_not_called()

    first = propose_module_extraction("acme/demo", tmp_path, deps, dry_run=False)
    assert first.status == "proposal_opened"
    assert first.issue_url == "https://github.com/acme/demo/issues/99"
    repo_mock.create_issue.assert_called_once()

    second = propose_module_extraction("acme/demo", tmp_path, deps, dry_run=False)
    assert second.status == "already_proposed"
    assert repo_mock.create_issue.call_count == 1


def test_discord_notifier_phase6_embeds() -> None:
    """Verify DiscordNotifier sends scaffold and extraction proposal embeds."""
    sent: list[dict[str, Any]] = []
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: (
                sent.append(json.loads(req.content.decode("utf-8"))),
                httpx.Response(204),
            )[1]
        )
    )
    notifier = DiscordNotifier(
        "https://discord.com/api/webhooks/12345/secret_tok",
        http_client=client,
    )

    assert notifier.notify_scaffold_result(
        ScaffoldResult(
            idea_repo_name="smart-cli",
            status="repo_created",
            repo_url="https://github.com/acme/smart-cli",
            reason="Created",
        )
    ) is True
    assert notifier.notify_extraction_proposal(
        ExtractionProposalResult(
            repo_full_name="acme/demo",
            status="proposal_opened",
            folder_path="src/api_client",
            issue_url="https://github.com/acme/demo/issues/99",
            reason="Reusable SDK",
        )
    ) is True
    assert notifier.notify_extraction_proposal(
        ExtractionProposalResult(repo_full_name="acme/demo", status="no_candidate")
    ) is False
    assert len(sent) == 2
