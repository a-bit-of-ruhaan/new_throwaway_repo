"""Unit tests for central Pydantic Settings configuration and env parity."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from src.config import Settings

_ROOT = Path(__file__).resolve().parent.parent


def test_settings_defaults() -> None:
    """Verify safe default settings and Phase 2-6 guardrails."""
    settings = Settings(_env_file=None)
    assert settings.gemini_model == "gemini-4-hydrogen"
    assert settings.protected_branches == ("main", "master")
    assert settings.sandbox_timeout_seconds == 120
    assert settings.sandbox_mem_limit == "512m"
    assert settings.sandbox_cpus == 1.0
    assert settings.sandbox_pids_limit == 128
    assert settings.sandbox_max_output_bytes == 32_768
    assert settings.sandbox_python_image == "python:3.12-slim"
    assert settings.sandbox_node_image == "node:22-slim"
    assert settings.git_author_name == "Repo Maintainer Agent"
    assert settings.git_author_email == "agent@repo-maintainer.local"
    assert settings.ai_ready_label == "ai-ready"
    assert settings.tier2_max_diff_lines == 120
    assert settings.max_tokens_per_run == 150_000


def test_settings_rejects_invalid_mem_limit() -> None:
    """Reject malformed Docker memory limits."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_mem_limit="512mb")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_mem_limit="-128m")


def test_settings_validates_sandbox_bounds() -> None:
    """Enforce numeric bounds for timeout, CPUs, PIDs, and output size."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_timeout_seconds=1)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_cpus=8.0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_pids_limit=4)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, sandbox_max_output_bytes=100)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, tier2_max_diff_lines=5)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, tier2_max_diff_lines=2000)


def test_opted_in_repos_and_workflow_env_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify OPTED_IN_REPOS formats and parity across config.py, .env.example, and agent_cron.yml."""
    # Empty OPTED_IN_REPOS and IDEAS_REPO (as when GitHub vars are unset) must not raise
    monkeypatch.setenv("OPTED_IN_REPOS", "")
    monkeypatch.setenv("IDEAS_REPO", "")
    monkeypatch.setenv("STATE_DB_PATH", "")
    empty_settings = Settings(_env_file=None)
    assert empty_settings.repo_list == []
    assert empty_settings.ideas_repo is None
    assert empty_settings.state_db_path is None

    # Comma-separated OPTED_IN_REPOS
    monkeypatch.setenv("OPTED_IN_REPOS", "acme/one, acme/two")
    csv_settings = Settings(_env_file=None)
    assert csv_settings.repo_list == ["acme/one", "acme/two"]

    # JSON array + full workflow env parity check
    monkeypatch.setenv("OPTED_IN_REPOS", '["acme/demo"]')
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_test_token_1234567890abcdef123456")
    monkeypatch.setenv("MAX_PRS_PER_DAY", "3")
    monkeypatch.setenv("MAX_TOKENS_PER_DAY", "150000")
    monkeypatch.setenv("SANDBOX_PYTHON_IMAGE", "repo-maintainer-python-sandbox:latest")
    monkeypatch.setenv("IDEAS_REPO", "acme/ideas")
    monkeypatch.setenv("ALLOW_REPO_CREATION", "true")
    monkeypatch.setenv("MAX_REPOS_PER_DAY", "2")
    monkeypatch.setenv("STATE_DB_PATH", "data/agent_state.db")

    loaded = Settings(_env_file=None)
    assert loaded.repo_list == ["acme/demo"]
    assert loaded.gemini_model == "gemini-4-hydrogen"
    assert loaded.github_token is not None
    assert loaded.max_prs_per_run == 3
    assert loaded.max_tokens_per_run == 150_000
    assert loaded.sandbox_python_image == "repo-maintainer-python-sandbox:latest"
    assert loaded.ideas_repo == "acme/ideas"
    assert loaded.allow_repo_creation is True
    assert loaded.max_repos_per_day == 2
    assert loaded.state_db_path == Path("data/agent_state.db")

    # Verify every non-INPUT_* env key in agent_cron.yml exists in .env.example
    env_example_keys = {
        line.split("=", 1)[0].strip()
        for line in (_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    }
    cron_doc = yaml.safe_load((_ROOT / ".github" / "workflows" / "agent_cron.yml").read_text(encoding="utf-8"))
    run_step = next(
        s
        for s in cron_doc["jobs"]["maintain"]["steps"]
        if s.get("name") == "Run Autonomous Repo Maintainer"
    )
    cron_env = run_step["env"]
    cron_config_keys = {k for k in cron_env if not k.startswith("INPUT_")}
    assert cron_config_keys <= env_example_keys
