"""Deterministic secret scanner for repository content prior to git push."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import overload

_SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b")),
    (
        "discord_webhook",
        re.compile(
            r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+"
        ),
    ),
    (
        "private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("stripe_secret", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("database_uri", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s]+:[^\s]+@[^\s]+", re.IGNORECASE)),
)

_IGNORED_DIRS: frozenset[str] = frozenset({".git", ".venv", "__pycache__", "node_modules"})
_SAFE_ENV_NAMES: frozenset[str] = frozenset({".env.example", ".env.sample", ".env.template"})


@dataclass(frozen=True)
class SecretFinding:
    """Single detected secret occurrence without exposing the raw secret."""

    rule_id: str
    file_path: str
    line_number: int


@dataclass(frozen=True)
class SecretScanResult:
    """Result of scanning text or files for hardcoded secrets."""

    findings: tuple[SecretFinding, ...] = field(default_factory=tuple)

    @property
    def is_clean(self) -> bool:
        """Return True only when zero secrets were detected."""
        return len(self.findings) == 0


def _is_env_secret_file(path: Path) -> bool:
    name = path.name
    if name in _SAFE_ENV_NAMES:
        return False
    return name == ".env" or name.startswith(".env.")


def has_secrets(findings: Sequence[SecretFinding] | SecretScanResult) -> bool:
    """Return True if one or more secret findings exist."""
    if isinstance(findings, SecretScanResult):
        return not findings.is_clean
    return len(findings) > 0


def scan_text(content: str, file_path: str = "<memory>") -> SecretScanResult:
    """Scan a text buffer line-by-line for known secret patterns."""
    findings: list[SecretFinding] = []
    for line_number, line in enumerate(content.splitlines(), start=1):
        for rule_id, pattern in _SECRET_RULES:
            if pattern.search(line):
                findings.append(
                    SecretFinding(
                        rule_id=rule_id,
                        file_path=file_path,
                        line_number=line_number,
                    )
                )
    return SecretScanResult(findings=tuple(findings))


def _scan_single_file(file_path: Path, display_path: str) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    if _is_env_secret_file(file_path):
        findings.append(
            SecretFinding(rule_id="env_file", file_path=display_path, line_number=1)
        )
    if not file_path.is_file():
        return findings
    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return findings
    findings.extend(scan_text(text, file_path=display_path).findings)
    return findings


@overload
def scan_files(paths: Path, root: list[str]) -> list[SecretFinding]: ...


@overload
def scan_files(paths: list[Path], root: Path | None = None) -> SecretScanResult: ...


def scan_files(
    paths: Path | list[Path],
    root: list[str] | Path | None = None,
) -> list[SecretFinding] | SecretScanResult:
    """Scan changed files for secrets and disallowed `.env` files.

    Supports both:
    - `scan_files(repo_path, changed_files)` -> `list[SecretFinding]`
    - `scan_files(file_paths, root=...)` -> `SecretScanResult`
    """
    if isinstance(paths, Path):
        if not isinstance(root, list):
            raise TypeError("When first argument is a repo Path, second argument must be list[str].")
        findings: list[SecretFinding] = []
        for rel in root:
            findings.extend(_scan_single_file(paths / rel, display_path=rel))
        return findings

    all_findings: list[SecretFinding] = []
    base_root = root if isinstance(root, Path) else None
    for file_path in paths:
        if not file_path.is_file():
            continue
        display_path = str(file_path.relative_to(base_root)) if base_root else str(file_path)
        all_findings.extend(_scan_single_file(file_path, display_path=display_path))
    return SecretScanResult(findings=tuple(all_findings))


def scan_directory(directory: Path) -> SecretScanResult:
    """Recursively scan a repository directory for secrets."""
    if not directory.is_dir():
        raise ValueError(f"Directory does not exist: {directory}")

    candidate_files: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if any(part in _IGNORED_DIRS for part in path.parts):
            continue
        if path.is_file():
            candidate_files.append(path)
    result = scan_files(candidate_files, root=directory)
    assert isinstance(result, SecretScanResult)
    return result
