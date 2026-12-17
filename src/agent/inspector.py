"""Deterministic repository context collector for Gemini planning and coding prompts."""

from __future__ import annotations

from pathlib import Path

from src.github_tools.models import CommitSummary, IssueSummary

_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".next",
        "coverage",
    }
)

_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".webp",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".whl",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pyc",
        ".pyo",
        ".bin",
        ".woff",
        ".woff2",
    }
)

_PRIORITY_FILENAMES: dict[str, int] = {
    "README.md": 0,
    "readme.md": 0,
    "pyproject.toml": 1,
    "requirements.txt": 2,
    "package.json": 3,
}


def _is_sensitive_file(path: Path) -> bool:
    name = path.name
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if path.suffix.lower() in {".pem", ".key"}:
        return True
    if name in {"id_rsa", "id_ed25519"}:
        return True
    return False


def _is_binary_file(path: Path) -> bool:
    if path.suffix.lower() in _BINARY_EXTENSIONS:
        return True
    try:
        chunk = path.read_bytes()[:8192]
    except OSError:
        return True
    return b"\x00" in chunk


def _file_priority(rel_posix: str) -> tuple[int, str]:
    basename = Path(rel_posix).name
    if rel_posix in _PRIORITY_FILENAMES:
        return (_PRIORITY_FILENAMES[rel_posix], rel_posix)
    if basename in _PRIORITY_FILENAMES:
        return (_PRIORITY_FILENAMES[basename], rel_posix)
    lower = rel_posix.lower()
    if lower.startswith("tests/") or basename.startswith("test_"):
        return (20, rel_posix)
    return (10, rel_posix)


def collect_repo_context(
    repo_path: Path,
    recent_commits: list[CommitSummary],
    max_files: int = 35,
    max_total_chars: int = 45_000,
    max_file_chars: int = 6_000,
    ai_ready_issues: list[IssueSummary] | None = None,
    dependency_report: str = "",
) -> str:
    """Walk `repo_path` deterministically and build a bounded prompt context snapshot."""
    if not repo_path.exists() or not repo_path.is_dir():
        raise ValueError(f"Repository path must be an existing directory: {repo_path}")

    candidates: list[tuple[str, Path]] = []
    for path in sorted(repo_path.rglob("*")):
        rel_parts = path.relative_to(repo_path).parts
        if any(part in _IGNORED_DIRS for part in rel_parts):
            continue
        if not path.is_file():
            continue
        if _is_sensitive_file(path) or _is_binary_file(path):
            continue
        candidates.append((path.relative_to(repo_path).as_posix(), path))

    tree_lines = [rel for rel, _ in candidates[:200]]
    if len(candidates) > 200:
        tree_lines.append(f"... ({len(candidates) - 200} more files)")

    commit_lines: list[str] = []
    for commit in recent_commits[:10]:
        subject = commit.message.splitlines()[0] if commit.message else ""
        files_preview = ", ".join(commit.files[:5]) if commit.files else "none"
        commit_lines.append(
            f"- {commit.sha[:7]} ({commit.date_iso}) {subject} [files: {files_preview}]"
        )
    if not commit_lines:
        commit_lines.append("- (no recent commits)")

    header_parts = [
        "### Directory Tree",
        *(tree_lines or ["(empty repository)"]),
        "",
        "### Recent Commits",
        *commit_lines,
    ]
    if ai_ready_issues:
        header_parts.extend(["", "### Open ai-ready Issues"])
        for issue in ai_ready_issues[:10]:
            body_preview = " ".join(issue.body.splitlines())[:250]
            header_parts.append(f"- #{issue.number}: {issue.title} — {body_preview}")
    if dependency_report.strip():
        header_parts.extend(["", "### Dependencies & Security Advisories", dependency_report.strip()])
    header_parts.extend(["", "### File Contents"])
    header = "\n".join(header_parts)

    sections: list[str] = [header]
    total_chars = len(header)

    prioritized = sorted(candidates, key=lambda item: _file_priority(item[0]))[:max_files]
    for rel_posix, file_path in prioritized:
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if len(text) > max_file_chars:
            text = f"{text[:max_file_chars]}\n...[FILE TRUNCATED]"

        block = f"\n--- {rel_posix} ---\n{text}"
        remaining = max_total_chars - total_chars
        if remaining <= 0:
            break
        if len(block) > remaining:
            if remaining > 64:
                sections.append(f"{block[:remaining - 24]}\n...[CONTEXT TRUNCATED]")
            break

        sections.append(block)
        total_chars += len(block)

    result = "\n".join(sections)
    if len(result) > max_total_chars:
        result = result[: max_total_chars - 24] + "\n...[CONTEXT TRUNCATED]"
    return result
