"""Safe repository file editing and working-tree reset utilities."""

from __future__ import annotations

from pathlib import Path

from git import Repo

from src.agent.schemas import FileEdit

FORBIDDEN_EDIT_PREFIXES: tuple[str, ...] = (".git/", ".github/workflows/")


def _validate_edit_path(repo_root: Path, raw_path: str) -> tuple[Path, str]:
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        raise ValueError("Edit path must be a non-empty relative path.")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ValueError(f"Absolute paths are forbidden in edits: '{raw_path}'.")

    path_obj = Path(cleaned)
    if path_obj.is_absolute() or ".." in path_obj.parts:
        raise ValueError(f"Path traversal is forbidden in edits: '{raw_path}'.")

    rel_posix = path_obj.as_posix()
    for prefix in FORBIDDEN_EDIT_PREFIXES:
        bare_dir = prefix.rstrip("/")
        if rel_posix == bare_dir or rel_posix.startswith(prefix):
            raise ValueError(f"Editing protected path '{rel_posix}' is forbidden.")

    basename = path_obj.name
    if (
        basename == ".env"
        or (basename.startswith(".env.") and basename != ".env.example")
        or path_obj.suffix.lower() in {".pem", ".key"}
        or basename in {"id_rsa", "id_ed25519"}
    ):
        raise ValueError(f"Writing sensitive credential file '{rel_posix}' is forbidden.")

    resolved = (repo_root / rel_posix).resolve()
    if not resolved.is_relative_to(repo_root) or resolved == repo_root:
        raise ValueError(f"Edit path resolves outside repository root: '{raw_path}'.")

    return resolved, rel_posix


def apply_file_edits(repo_path: Path, edits: list[FileEdit]) -> list[str]:
    """Validate and apply `FileEdit` entries inside `repo_path`, returning modified paths."""
    repo_root = repo_path.resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise ValueError(f"Repository path must be an existing directory: {repo_path}")

    modified: set[str] = set()
    validated: list[tuple[Path, str, FileEdit]] = []

    for edit in edits:
        target, rel_posix = _validate_edit_path(repo_root, edit.path)
        if edit.action == "update" and not target.is_file():
            raise FileNotFoundError(
                f"Cannot update nonexistent file '{rel_posix}'."
            )
        validated.append((target, rel_posix, edit))

    for target, rel_posix, edit in validated:
        if edit.action == "create":
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(edit.content, encoding="utf-8")
        modified.add(rel_posix)

    return sorted(modified)


def reset_working_tree(repo_path: Path) -> None:
    """Reset tracked changes and clean untracked files on the current branch."""
    with Repo(repo_path) as repo:
        repo.git.reset("--hard", "HEAD")
        repo.git.clean("-fd")
