"""Unit tests for Phase 4 repository context inspector."""

from __future__ import annotations

from pathlib import Path

from src.agent.inspector import collect_repo_context
from src.github_tools.models import CommitSummary


def test_collect_repo_context_skips_ignored_sensitive_binary_and_includes_readme(
    tmp_path: Path,
) -> None:
    """Exclude .git, node_modules, .env, binary files while keeping README and commits."""
    (tmp_path / "README.md").write_text("# Demo Project\nHelpful docs.\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def hello() -> str:\n    return 'hi'\n", encoding="utf-8")

    # Ignored / sensitive / binary
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pkg.js").write_text("module.exports = {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=supersecret\n", encoding="utf-8")
    (tmp_path / "logo.bin").write_bytes(b"\x89PNG\x00\x00\x00\x00")

    commits = [
        CommitSummary(
            sha="1234567890abcdef",
            message="feat: initial commit",
            author="Alice",
            date_iso="2026-12-17T10:00:00+00:00",
            files=["README.md", "src/app.py"],
        )
    ]

    snapshot = collect_repo_context(tmp_path, commits)

    assert "README.md" in snapshot
    assert "# Demo Project" in snapshot
    assert "1234567" in snapshot
    assert "feat: initial commit" in snapshot
    assert "supersecret" not in snapshot
    assert "node_modules" not in snapshot
    assert ".git/config" not in snapshot
    assert "logo.bin" not in snapshot


def test_collect_repo_context_respects_max_total_chars(tmp_path: Path) -> None:
    """Enforce global max_total_chars limit without exceeding budget."""
    (tmp_path / "README.md").write_text("R" * 1500, encoding="utf-8")
    (tmp_path / "big.py").write_text("X" * 2000, encoding="utf-8")

    snapshot = collect_repo_context(
        tmp_path,
        recent_commits=[],
        max_total_chars=800,
        max_file_chars=600,
    )

    assert len(snapshot) <= 800
    assert "CONTEXT TRUNCATED" in snapshot or "FILE TRUNCATED" in snapshot
