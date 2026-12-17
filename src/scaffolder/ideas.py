"""Parsers for approved scaffolding ideas from GitHub issues and `ideas.md`."""

from __future__ import annotations

import re

from src.github_tools.models import IssueSummary
from src.scaffolder.models import IdeaSpec

_REPO_LINE_RE = re.compile(r"(?im)^\s*repo\s*:\s*([a-z0-9][a-z0-9_-]{1,49})\s*$")
_STACK_LINE_RE = re.compile(r"(?im)^\s*stack\s*:\s*(fastapi|nextjs|python-cli)\s*$")
_IDEAS_MD_LINE_RE = re.compile(
    r"^\s*-\s*\[\s\]\s*\[approved\]\s+([a-zA-Z0-9][a-zA-Z0-9_-]{1,49})\s*"
    r"\(\s*(fastapi|nextjs|python-cli)\s*\)\s*:\s*(.+)$",
    re.IGNORECASE,
)


def _sanitize_repo_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")[:50].strip("-")
    if len(cleaned) < 2:
        return "new-idea-app"
    return cleaned


def parse_ideas_from_issues(
    issues: list[IssueSummary],
    approved_label: str = "scaffold-approved",
    done_label: str = "scaffolded",
) -> list[IdeaSpec]:
    """Extract approved `IdeaSpec` entries from issues not yet marked `done_label`."""
    approved_lower = approved_label.strip().lower()
    done_lower = done_label.strip().lower()
    specs: list[IdeaSpec] = []

    for issue in issues:
        labels_lower = {lbl.strip().lower() for lbl in issue.labels}
        if approved_lower not in labels_lower or done_lower in labels_lower:
            continue

        body = issue.body or ""
        repo_match = _REPO_LINE_RE.search(body)
        raw_repo_name = repo_match.group(1) if repo_match else issue.title
        repo_name = _sanitize_repo_name(raw_repo_name)

        stack_match = _STACK_LINE_RE.search(body)
        if stack_match:
            stack = stack_match.group(1).lower()
        elif "fastapi" in labels_lower:
            stack = "fastapi"
        elif "nextjs" in labels_lower:
            stack = "nextjs"
        else:
            stack = "python-cli"

        specs.append(
            IdeaSpec(
                source_type="issue",
                source_id=str(issue.number),
                repo_name=repo_name,
                description=issue.title.strip(),
                stack=stack,  # type: ignore[arg-type]
                requirements=body.strip(),
            )
        )
    return specs


def parse_ideas_markdown(markdown_text: str) -> list[IdeaSpec]:
    """Parse explicitly approved `- [ ] [approved] <name> (<stack>): <desc>` lines."""
    specs: list[IdeaSpec] = []
    for idx, line in enumerate(markdown_text.splitlines(), start=1):
        match = _IDEAS_MD_LINE_RE.match(line)
        if not match:
            continue
        repo_name = _sanitize_repo_name(match.group(1))
        stack = match.group(2).lower()
        description = match.group(3).strip()
        specs.append(
            IdeaSpec(
                source_type="ideas_md",
                source_id=f"line-{idx}",
                repo_name=repo_name,
                description=description,
                stack=stack,  # type: ignore[arg-type]
                requirements=description,
            )
        )
    return specs
