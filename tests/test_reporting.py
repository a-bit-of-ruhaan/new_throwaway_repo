"""Unit tests for Phase 5 Markdown/JSON run reporting and GitHub Actions workflows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from src.agent.schemas import AgentRunSummary
from src.notifications import (
    export_json_report,
    render_markdown_summary,
    write_step_summary,
)

_ROOT = Path(__file__).resolve().parent.parent


def test_render_markdown_summary_table_links_and_dry_run_badge() -> None:
    """Render Markdown summary with budget header, table rows, PR links, and dry-run badge."""
    summaries = [
        AgentRunSummary(
            repo_full_name="acme/demo",
            status="pr_opened",
            task_category="docs_sync",
            branch_name="ai/docs-2026-12-17",
            pr_url="https://github.com/acme/demo/pull/8",
            pr_number=8,
            attempts=1,
            tokens_spent=1100,
            reason="Updated README",
        ),
        AgentRunSummary(
            repo_full_name="acme/clean",
            status="no_action",
            attempts=0,
            tokens_spent=400,
            reason="No changes needed",
        ),
    ]

    md = render_markdown_summary(
        summaries=summaries,
        prs_used=1,
        max_prs=3,
        tokens_used=1500,
        max_tokens=150_000,
        dry_run=True,
    )

    assert "`[DRY RUN]`" in md
    assert "PRs `1/3` | Tokens `1500/150000`" in md
    assert "[#8](https://github.com/acme/demo/pull/8)" in md
    assert "| acme/demo | `pr_opened` |" in md
    assert "| acme/clean | `no_action` |" in md


def test_write_step_summary_explicit_and_env_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Write Markdown summary to explicit path and GITHUB_STEP_SUMMARY fallback."""
    explicit = tmp_path / "reports" / "summary.md"
    written = write_step_summary("## Run 1", summary_path=explicit)
    assert written == explicit
    assert explicit.read_text(encoding="utf-8") == "## Run 1\n"

    gh_summary = tmp_path / "gh_step_summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(gh_summary))
    written_env = write_step_summary("## Run 2")
    assert written_env == gh_summary
    assert gh_summary.read_text(encoding="utf-8") == "## Run 2\n"

    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert write_step_summary("## Ignored") is None


def test_export_json_report(tmp_path: Path) -> None:
    """Export valid JSON report containing timestamp and serialized AgentRunSummary items."""
    out_file = tmp_path / "out" / "report.json"
    summaries = [
        AgentRunSummary(
            repo_full_name="acme/demo",
            status="dry_run_passed",
            task_category="tests_hygiene",
            branch_name="ai/tests-2026-12-17",
            attempts=2,
            tokens_spent=2200,
            reason="Dry run ok",
        )
    ]

    result_path = export_json_report(summaries, out_file)
    assert result_path == out_file
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert "generated_at_utc" in payload
    assert len(payload["results"]) == 1
    assert payload["results"][0]["repo_full_name"] == "acme/demo"
    assert payload["results"][0]["status"] == "dry_run_passed"


def test_github_workflows_exist_and_parse_cleanly() -> None:
    """Validate .github/workflows/agent_cron.yml and ci.yml structure via PyYAML."""
    cron_path = _ROOT / ".github" / "workflows" / "agent_cron.yml"
    ci_path = _ROOT / ".github" / "workflows" / "ci.yml"
    assert cron_path.is_file()
    assert ci_path.is_file()

    cron_doc = yaml.safe_load(cron_path.read_text(encoding="utf-8"))
    # PyYAML parses unquoted `on:` as boolean True unless quoted; handle both keys cleanly
    cron_on = cron_doc.get("on", cron_doc.get(True))
    assert cron_doc["name"] == "Autonomous Repo Maintainer"
    assert cron_on["schedule"] == [{"cron": "30 6 * * *"}]
    assert "workflow_dispatch" in cron_on
    assert cron_on["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    assert cron_doc["concurrency"]["group"] == "repo-maintainer-agent"
    assert cron_doc["concurrency"]["cancel-in-progress"] is False
    assert cron_doc["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
        "issues": "write",
    }

    maintain_job = cron_doc["jobs"]["maintain"]
    run_step = next(
        s for s in maintain_job["steps"] if s.get("name") == "Run Autonomous Repo Maintainer"
    )
    env = run_step["env"]
    assert env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["GITHUB_TOKEN"] in {
        "${{ github.token }}",
        "${{ secrets.AGENT_GITHUB_TOKEN || github.token }}",
    }
    assert env["DISCORD_WEBHOOK_URL"] == "${{ secrets.DISCORD_WEBHOOK_URL }}"
    assert env["OPTED_IN_REPOS"] == "${{ vars.OPTED_IN_REPOS }}"

    ci_doc = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    ci_on = ci_doc.get("on", ci_doc.get(True))
    assert "push" in ci_on
    assert "pull_request" in ci_on
    steps_cmds = " ".join(s.get("run", "") for s in ci_doc["jobs"]["test"]["steps"])
    assert 'pytest -v -m "not docker"' in steps_cmds


def test_cli_test_notify_and_summary_file_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise --test-notify (missing & configured) and --summary-file / --no-notify CLI paths."""
    from src.config import Settings
    from src.main import main as cli_main

    monkeypatch.setattr("src.main.get_settings", lambda: Settings(_env_file=None))
    assert cli_main(["--test-notify"]) == 1

    monkeypatch.setattr(
        "src.main.get_settings",
        lambda: Settings(
            _env_file=None,
            discord_webhook_url="https://discord.com/api/webhooks/12345/secret_tok",
        ),
    )
    monkeypatch.setattr("src.main.DiscordNotifier.send_test_message", lambda _self: True)
    assert cli_main(["--test-notify"]) == 0

    summary_file = tmp_path / "cli_summary.md"
    monkeypatch.setattr(
        "src.main.get_settings",
        lambda: Settings(
            _env_file=None,
            github_token="ghp_test_token_1234567890abcdef123456",
            gemini_api_key="AIzaSyDummyKeyValue123456789012345",
            github_opted_in_repos=["acme/demo"],
            workspace_dir=tmp_path / "workspaces",
            state_db_path=tmp_path / "agent_state.db",
        ),
    )
    monkeypatch.setattr(
        "src.main.run_repo_maintenance",
        lambda **_kwargs: AgentRunSummary(
            repo_full_name="acme/demo",
            status="dry_run_passed",
            task_category="docs_sync",
            branch_name="ai/docs-2026-12-17",
            attempts=1,
            tokens_spent=500,
            reason="Dry run ok",
        ),
    )
    rc = cli_main(["--repo", "acme/demo", "--dry-run", "--no-notify", "--summary-file", str(summary_file)])
    assert rc == 0
    assert summary_file.is_file()
    assert "acme/demo" in summary_file.read_text(encoding="utf-8")
