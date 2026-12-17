"""Markdown GitHub Step Summary and JSON run reporting utilities."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from src.agent.schemas import AgentRunSummary


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").replace("\r", " ").strip()


def render_markdown_summary(
    summaries: list[AgentRunSummary],
    prs_used: int,
    max_prs: int,
    tokens_used: int,
    max_tokens: int,
    dry_run: bool = False,
) -> str:
    """Render a Markdown run dashboard suitable for `$GITHUB_STEP_SUMMARY`."""
    mode_badge = " `[DRY RUN]`" if dry_run else ""
    lines: list[str] = [
        f"## Autonomous GitHub Repo Maintainer Summary{mode_badge}",
        "",
        f"**Daily Budget:** PRs `{prs_used}/{max_prs}` | Tokens `{tokens_used}/{max_tokens}`",
        "",
        "| Repo | Status | Task | Branch | PR | Attempts | Tokens | Notes |",
        "| --- | --- | --- | --- | --- | ---: | ---: | --- |",
    ]

    for item in summaries:
        pr_cell = (
            f"[#{item.pr_number}]({item.pr_url})"
            if item.pr_url and item.pr_number is not None
            else (item.pr_url or "-")
        )
        notes = _escape_cell(item.reason[:120] if item.reason else "-")
        lines.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(item.repo_full_name),
                    f"`{item.status}`",
                    f"`{item.task_category or '-'}`",
                    f"`{item.branch_name or '-'}`",
                    pr_cell,
                    str(item.attempts),
                    str(item.tokens_spent),
                    notes,
                ]
            )
            + " |"
        )

    if not summaries:
        lines.append("| - | `no_action` | - | - | - | 0 | 0 | No repositories processed |")

    return "\n".join(lines)


def write_step_summary(
    markdown: str,
    summary_path: Path | None = None,
) -> Path | None:
    """Append `markdown` to `summary_path` or `$GITHUB_STEP_SUMMARY` if configured."""
    target: Path | None = summary_path
    if target is None:
        env_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
        if not env_path:
            return None
        target = Path(env_path)

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(markdown.rstrip() + "\n")
    return target


def export_json_report(
    summaries: list[AgentRunSummary],
    output_path: Path,
) -> Path:
    """Export a timestamped JSON report of all repository run summaries."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "results": [item.model_dump(mode="json") for item in summaries],
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path
