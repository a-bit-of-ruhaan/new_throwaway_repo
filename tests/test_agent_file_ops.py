"""Unit tests for Phase 4 safe repository file editing and reset helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
from git import Actor, Repo

from src.agent.file_ops import apply_file_edits, reset_working_tree
from src.agent.schemas import FileEdit


def test_apply_file_edits_create_and_update(tmp_path: Path) -> None:
    """Create nested files and update existing files safely."""
    existing = tmp_path / "README.md"
    existing.write_text("# Old\n", encoding="utf-8")

    modified = apply_file_edits(
        tmp_path,
        [
            FileEdit(path="README.md", action="update", content="# Updated\n"),
            FileEdit(path="tests/test_utils.py", action="create", content="def test_x(): pass\n"),
        ],
    )

    assert modified == ["README.md", "tests/test_utils.py"]
    assert existing.read_text(encoding="utf-8") == "# Updated\n"
    assert (tmp_path / "tests" / "test_utils.py").read_text(encoding="utf-8") == "def test_x(): pass\n"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../escape.py",
        "sub/../../escape.py",
        "/etc/passwd",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
        ".git/config",
        ".github/workflows/ci.yml",
        ".env",
        ".env.production",
        "certs/secret.pem",
        "keys/private.key",
    ],
)
def test_apply_file_edits_blocks_unsafe_paths(tmp_path: Path, bad_path: str) -> None:
    """Reject traversal, absolute paths, .git, workflows, and secret files."""
    with pytest.raises(ValueError):
        apply_file_edits(
            tmp_path,
            [FileEdit(path=bad_path, action="create", content="x")],
        )


def test_apply_file_edits_rejects_update_on_missing_file(tmp_path: Path) -> None:
    """Raise FileNotFoundError when action='update' targets a nonexistent file."""
    with pytest.raises(FileNotFoundError):
        apply_file_edits(
            tmp_path,
            [FileEdit(path="missing.py", action="update", content="x = 1\n")],
        )


def test_reset_working_tree_reverts_tracked_and_removes_untracked(tmp_path: Path) -> None:
    """Ensure reset_working_tree restores clean repository state."""
    repo = Repo.init(tmp_path, initial_branch="main")
    readme = tmp_path / "README.md"
    readme.write_text("# Clean\n", encoding="utf-8")
    repo.index.add(["README.md"])
    author = Actor("Test", "test@example.com")
    repo.index.commit("Initial", author=author, committer=author)

    readme.write_text("# Dirty\n", encoding="utf-8")
    untracked = tmp_path / "temp.txt"
    untracked.write_text("junk", encoding="utf-8")

    reset_working_tree(tmp_path)
    assert readme.read_text(encoding="utf-8") == "# Clean\n"
    assert not untracked.exists()
