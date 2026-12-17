"""Integration tests for GitWorkspaceManager using local bare Git repos."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from git import Actor, Repo

from src.github_tools import (
    GitHubToolError,
    GitWorkspaceManager,
    ProtectedBranchError,
    SecretDetectedError,
    VerificationGateError,
)
from src.sandbox.models import SandboxResult


def _passing_sandbox_result() -> list[SandboxResult]:
    return [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=0,
            stdout="1 passed\n",
            stderr="",
            duration_seconds=0.4,
        )
    ]


def _setup_bare_remote(tmp_path: Path) -> Path:
    """Create a bare remote repository seeded with an initial commit on `main`."""
    bare_dir = tmp_path / "remote.git"
    Repo.init(bare_dir, bare=True, initial_branch="main")

    seed_dir = tmp_path / "seed"
    seed_repo = Repo.init(seed_dir, initial_branch="main")
    readme = seed_dir / "README.md"
    readme.write_text("# Demo Repo\n", encoding="utf-8")
    seed_repo.index.add(["README.md"])
    author = Actor("Seed User", "seed@example.com")
    seed_repo.index.commit("Initial commit", author=author, committer=author)
    seed_repo.create_remote("origin", str(bare_dir))
    seed_repo.git.push("--set-upstream", "origin", "main")
    return bare_dir


def test_clone_refresh_branch_commit_and_push_to_bare_remote(tmp_path: Path) -> None:
    """Verify full clone, refresh, feature branch creation, diff stats, and gated push."""
    bare_dir = _setup_bare_remote(tmp_path)
    workspaces = tmp_path / "workspaces"
    token = "ghp_secret_test_token_1234567890abcdef"
    manager = GitWorkspaceManager(
        workspace_dir=workspaces,
        github_token=token,
        allowed_repos=["acme/demo"],
        author_name="Repo Maintainer Agent",
        author_email="agent@repo-maintainer.local",
    )

    repo_path = manager.clone_or_refresh(
        "acme/demo",
        remote_url=str(bare_dir),
        base_branch="main",
    )
    assert (repo_path / "README.md").is_file()

    # Ensure token is never stored in .git/config
    git_config_text = (repo_path / ".git" / "config").read_text(encoding="utf-8")
    assert token not in git_config_text

    # Leave an untracked file and verify clone_or_refresh cleans it up
    (repo_path / "junk.txt").write_text("leftover", encoding="utf-8")
    manager.clone_or_refresh("acme/demo", remote_url=str(bare_dir), base_branch="main")
    assert not (repo_path / "junk.txt").exists()

    branch = manager.create_feature_branch(repo_path, "docs-sync", base_branch="main")
    assert branch.startswith("ai/docs-sync-")

    (repo_path / "README.md").write_text("# Demo Repo\nUpdated line\n", encoding="utf-8")
    (repo_path / "NOTES.md").write_text("line1\nline2\n", encoding="utf-8")

    changed = manager.get_changed_files(repo_path)
    assert changed == ["NOTES.md", "README.md"]
    stats = manager.get_diff_stats(repo_path)
    assert stats.files == ["NOTES.md", "README.md"]
    assert stats.insertions >= 3

    result = manager.commit_and_push(
        repo_full_name="acme/demo",
        repo_path=repo_path,
        branch_name=branch,
        base_branch="main",
        commit_message="docs: update README and notes",
        sandbox_results=_passing_sandbox_result(),
        push=True,
    )
    assert result.pushed is True
    assert result.branch_name == branch
    assert result.changed_files == ["NOTES.md", "README.md"]

    bare_repo = Repo(bare_dir)
    assert branch in [head.name for head in bare_repo.heads]
    assert bare_repo.heads[branch].commit.hexsha == result.commit_sha


def test_commit_and_push_blocks_protected_branch_and_failed_sandbox(tmp_path: Path) -> None:
    """Block pushes to main and fail closed when sandbox verification is empty or failing."""
    bare_dir = _setup_bare_remote(tmp_path)
    manager = GitWorkspaceManager(
        workspace_dir=tmp_path / "workspaces",
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        author_name="Agent",
        author_email="agent@example.com",
    )
    repo_path = manager.clone_or_refresh("acme/demo", remote_url=str(bare_dir), base_branch="main")
    (repo_path / "README.md").write_text("changed\n", encoding="utf-8")

    with pytest.raises(ProtectedBranchError):
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name="main",
            base_branch="main",
            commit_message="bad push",
            sandbox_results=_passing_sandbox_result(),
        )

    branch = manager.create_feature_branch(repo_path, "fix", base_branch="main")

    with pytest.raises(VerificationGateError):
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name=branch,
            base_branch="main",
            commit_message="missing sandbox",
            sandbox_results=[],
        )

    failed_sandbox = [
        SandboxResult(
            command=["pytest", "-q"],
            image="python:3.12-slim",
            exit_code=1,
            stdout="",
            stderr="failed",
            duration_seconds=0.2,
        )
    ]
    with pytest.raises(VerificationGateError):
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name=branch,
            base_branch="main",
            commit_message="failed sandbox",
            sandbox_results=failed_sandbox,
        )


def test_commit_and_push_blocks_secrets_and_env_files_before_commit(tmp_path: Path) -> None:
    """Block commit/push on fake keys or .env files without modifying git history."""
    bare_dir = _setup_bare_remote(tmp_path)
    manager = GitWorkspaceManager(
        workspace_dir=tmp_path / "workspaces",
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        author_name="Agent",
        author_email="agent@example.com",
    )
    repo_path = manager.clone_or_refresh("acme/demo", remote_url=str(bare_dir), base_branch="main")
    branch = manager.create_feature_branch(repo_path, "leak-test", base_branch="main")
    head_before = Repo(repo_path).head.commit.hexsha

    # Fake Gemini key
    (repo_path / "config_leak.py").write_text(
        'API_KEY = "AIzaSyDummyKeyValue123456789012345"\n',
        encoding="utf-8",
    )
    with pytest.raises(SecretDetectedError) as exc_info:
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name=branch,
            base_branch="main",
            commit_message="should fail",
            sandbox_results=_passing_sandbox_result(),
        )
    assert exc_info.value.findings
    assert "AIzaSyDummyKeyValue" not in str(exc_info.value)
    assert Repo(repo_path).head.commit.hexsha == head_before
    assert branch not in [h.name for h in Repo(bare_dir).heads]

    # Swap leak file for .env file
    (repo_path / "config_leak.py").unlink()
    (repo_path / ".env").write_text("SECRET=123\n", encoding="utf-8")
    with pytest.raises(SecretDetectedError) as env_exc:
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name=branch,
            base_branch="main",
            commit_message="should fail env",
            sandbox_results=_passing_sandbox_result(),
        )
    assert env_exc.value.findings[0].rule_id == "env_file"
    assert Repo(repo_path).head.commit.hexsha == head_before


def test_git_auth_env_and_redaction(tmp_path: Path) -> None:
    """Verify transient HTTP extraheader auth env and secret redaction."""
    token = "ghp_super_secret_token_9876543210abcd"
    manager = GitWorkspaceManager(
        workspace_dir=tmp_path,
        github_token=token,
        allowed_repos=["acme/demo"],
        author_name="Agent",
        author_email="agent@example.com",
    )
    env = manager._git_auth_env()
    expected_b64 = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")

    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {expected_b64}"

    leaked = f"fatal: auth failed with {token} and header {expected_b64}"
    redacted = manager._redact_text(leaked)
    assert token not in redacted
    assert expected_b64 not in redacted


def test_commit_and_push_empty_diff_raises(tmp_path: Path) -> None:
    """Raise GitHubToolError when attempting to commit with no modified files."""
    bare_dir = _setup_bare_remote(tmp_path)
    manager = GitWorkspaceManager(
        workspace_dir=tmp_path / "workspaces",
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        author_name="Agent",
        author_email="agent@example.com",
    )
    repo_path = manager.clone_or_refresh("acme/demo", remote_url=str(bare_dir), base_branch="main")
    branch = manager.create_feature_branch(repo_path, "noop", base_branch="main")

    with pytest.raises(GitHubToolError, match="No changes to commit"):
        manager.commit_and_push(
            repo_full_name="acme/demo",
            repo_path=repo_path,
            branch_name=branch,
            base_branch="main",
            commit_message="noop",
            sandbox_results=_passing_sandbox_result(),
        )
