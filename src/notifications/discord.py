"""Discord webhook notification client and rich embed builders."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import httpx

from src.agent.schemas import AgentRunSummary
from src.logging_config import get_logger
from src.scaffolder.models import ExtractionProposalResult, ScaffoldResult

_LOGGER = get_logger("notifications.discord")

_FOOTER_TEXT = "Autonomous GitHub Repo Maintainer"
_MAX_REASON_CHARS = 900
_MAX_RETRY_AFTER_SECONDS = 5.0
_WEBHOOK_TOKEN_PATTERN = re.compile(
    r"^(https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+)/[^/?#\s]+(.*)$"
)


def _redact_url(url: str) -> str:
    """Strip the secret token segment from a Discord webhook URL for safe logging."""
    match = _WEBHOOK_TOKEN_PATTERN.match(url.strip())
    if match:
        return f"{match.group(1)}/[REDACTED]{match.group(2)}"
    return "[REDACTED_WEBHOOK_URL]"


def _truncate_field(value: str, limit: int = _MAX_REASON_CHARS) -> str:
    cleaned = value.strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 3]}..."


def build_run_embed(summary: AgentRunSummary) -> dict[str, Any]:
    """Build a color-coded Discord embed summarizing a single repository run."""
    repo = summary.repo_full_name
    if summary.status == "pr_opened" and summary.draft:
        color = 0xF39C12
        title = f"Draft PR Needs Approval: {repo}"
    elif summary.status == "pr_opened":
        color = 0x2ECC71
        title = f"PR Opened: {repo}"
    elif summary.status == "dry_run_passed":
        color = 0x3498DB
        title = f"Dry Run Passed: {repo}"
    elif summary.status == "no_action":
        color = 0x95A5A6
        title = f"No Action Needed: {repo}"
    elif summary.status == "blocked_secret":
        color = 0xC0392B
        title = f"Blocked — Secret Detected: {repo}"
    else:
        color = 0xE74C3C
        label_map = {
            "failed_verification": "Verification Failed",
            "budget_exceeded": "Budget Exceeded",
            "error": "Maintenance Error",
        }
        prefix = label_map.get(summary.status, "Maintenance Issue")
        title = f"{prefix}: {repo}"

    fields: list[dict[str, Any]] = [
        {"name": "Status", "value": f"`{summary.status}`", "inline": True},
        {"name": "Task", "value": f"`{summary.task_category or 'none'}`", "inline": True},
        {"name": "Branch", "value": f"`{summary.branch_name or 'none'}`", "inline": True},
        {"name": "Attempts", "value": str(summary.attempts), "inline": True},
        {"name": "Tokens Spent", "value": str(summary.tokens_spent), "inline": True},
    ]

    if summary.pr_url:
        pr_label = f"#{summary.pr_number}" if summary.pr_number is not None else "View PR"
        fields.append(
            {
                "name": "Pull Request",
                "value": f"[{pr_label}]({summary.pr_url})",
                "inline": True,
            }
        )

    if summary.reason.strip():
        fields.append(
            {
                "name": "Reason",
                "value": _truncate_field(summary.reason),
                "inline": False,
            }
        )

    return {
        "title": title,
        "color": color,
        "fields": fields,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": _FOOTER_TEXT},
    }


def build_batch_digest_embed(
    summaries: list[AgentRunSummary],
    prs_used: int,
    max_prs: int,
    tokens_used: int,
    max_tokens: int,
) -> dict[str, Any]:
    """Build a concise batch digest embed across all repositories in a run."""
    has_blocking = any(
        item.status in {"blocked_secret", "error"} for item in summaries
    )
    has_failures = any(
        item.status in {"failed_verification", "budget_exceeded"} for item in summaries
    )
    has_prs = any(item.status == "pr_opened" for item in summaries)

    if has_blocking:
        color = 0xC0392B
    elif has_failures:
        color = 0xE74C3C
    elif has_prs:
        color = 0x2ECC71
    else:
        color = 0x3498DB

    lines: list[str] = []
    for item in summaries[:15]:
        pr_part = f" ([#{item.pr_number}]({item.pr_url}))" if item.pr_url else ""
        lines.append(f"- **{item.repo_full_name}**: `{item.status}`{pr_part}")
    if len(summaries) > 15:
        lines.append(f"- ... and {len(summaries) - 15} more")

    description = "\n".join(lines) if lines else "No repositories processed."

    return {
        "title": f"Maintenance Batch Digest ({len(summaries)} repo(s))",
        "description": _truncate_field(description, limit=1800),
        "color": color,
        "fields": [
            {
                "name": "Daily Budget Utilization",
                "value": f"PRs: {prs_used}/{max_prs} | Tokens: {tokens_used}/{max_tokens}",
                "inline": False,
            }
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": _FOOTER_TEXT},
    }


class DiscordNotifier:
    """Posts structured Discord embeds with rate-limit retry and fail-safe logging."""

    def __init__(
        self,
        webhook_url: str | None,
        timeout_seconds: float = 10.0,
        notify_on_no_action: bool = False,
        http_client: httpx.Client | None = None,
        *,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.webhook_url: str | None = webhook_url.strip() if webhook_url else None
        self.timeout_seconds: float = timeout_seconds
        self.notify_on_no_action: bool = notify_on_no_action
        self._http_client: httpx.Client | None = http_client
        self._sleep: Callable[[float], None] = sleep_fn or time.sleep

    def _post_json(self, payload: dict[str, Any]) -> httpx.Response:
        assert self.webhook_url is not None
        if self._http_client is not None:
            return self._http_client.post(
                self.webhook_url,
                json=payload,
                timeout=self.timeout_seconds,
            )
        with httpx.Client(timeout=self.timeout_seconds) as client:
            return client.post(self.webhook_url, json=payload)

    @staticmethod
    def _extract_retry_after(response: httpx.Response) -> float:
        delay = 1.0
        try:
            body = response.json()
            if isinstance(body, dict) and "retry_after" in body:
                delay = float(body["retry_after"])
        except Exception:  # noqa: BLE001
            header_val = response.headers.get("Retry-After")
            if header_val is not None:
                try:
                    delay = float(header_val)
                except ValueError:
                    delay = 1.0
        return max(0.0, min(delay, _MAX_RETRY_AFTER_SECONDS))

    def send_payload(self, payload: dict[str, Any]) -> bool:
        """POST a Discord webhook payload, retrying once on HTTP 429 without raising."""
        if not self.webhook_url:
            _LOGGER.debug("discord_notification_skipped_no_webhook")
            return False

        safe_url = _redact_url(self.webhook_url)
        try:
            response = self._post_json(payload)
            if response.status_code == 429:
                delay = self._extract_retry_after(response)
                _LOGGER.warning(
                    "discord_rate_limited_retrying",
                    extra={"webhook": safe_url, "retry_after_seconds": delay},
                )
                self._sleep(delay)
                response = self._post_json(payload)

            if 200 <= response.status_code < 300:
                return True

            _LOGGER.warning(
                "discord_notification_failed",
                extra={"webhook": safe_url, "status_code": response.status_code},
            )
            return False
        except httpx.HTTPError as exc:
            _LOGGER.warning(
                "discord_notification_http_error",
                extra={"webhook": safe_url, "error": type(exc).__name__},
            )
            return False
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "discord_notification_unexpected_error",
                extra={"webhook": safe_url, "error": type(exc).__name__},
            )
            return False

    def notify_run(self, summary: AgentRunSummary) -> bool:
        """Send an embed for a single repository run unless suppressed by `notify_on_no_action`."""
        if summary.status == "no_action" and not self.notify_on_no_action:
            return False
        embed = build_run_embed(summary)
        return self.send_payload({"embeds": [embed]})

    def notify_batch_digest(
        self,
        summaries: list[AgentRunSummary],
        prs_used: int,
        max_prs: int,
        tokens_used: int,
        max_tokens: int,
    ) -> bool:
        """Send a batch digest embed unless all runs were `no_action` and suppressed."""
        if (
            summaries
            and all(item.status == "no_action" for item in summaries)
            and not self.notify_on_no_action
        ):
            return False
        embed = build_batch_digest_embed(
            summaries=summaries,
            prs_used=prs_used,
            max_prs=max_prs,
            tokens_used=tokens_used,
            max_tokens=max_tokens,
        )
        return self.send_payload({"embeds": [embed]})

    def send_test_message(self) -> bool:
        """Send a green connection-test embed to verify webhook delivery."""
        embed = {
            "title": "Connection Test Passed",
            "description": "Discord webhook notifications are configured and reachable.",
            "color": 0x2ECC71,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": _FOOTER_TEXT},
        }
        return self.send_payload({"embeds": [embed]})

    def notify_scaffold_result(self, result: ScaffoldResult) -> bool:
        """Send a color-coded embed describing an Ideas repo scaffolding result."""
        if result.status == "skipped":
            return False

        status_styles: dict[str, tuple[int, str]] = {
            "repo_created": (0x2ECC71, f"New Repo Scaffolded: {result.idea_repo_name}"),
            "dry_run_passed": (0x3498DB, f"Dry-Run Scaffold Passed: {result.idea_repo_name}"),
            "blocked_secret": (0xC0392B, f"Scaffold Blocked (Secret): {result.idea_repo_name}"),
            "failed_verification": (0xE74C3C, f"Scaffold Failed Verification: {result.idea_repo_name}"),
            "budget_exceeded": (0xE74C3C, f"Scaffold Budget Exceeded: {result.idea_repo_name}"),
            "disabled": (0x95A5A6, f"Scaffold Disabled: {result.idea_repo_name}"),
            "error": (0xE74C3C, f"Scaffold Error: {result.idea_repo_name}"),
        }
        color, title = status_styles.get(
            result.status,
            (0xE74C3C, f"Scaffold Status ({result.status}): {result.idea_repo_name}"),
        )
        fields: list[dict[str, Any]] = [
            {"name": "Status", "value": f"`{result.status}`", "inline": True},
        ]
        if result.repo_url:
            fields.append(
                {"name": "Repository", "value": result.repo_url, "inline": True}
            )
        if result.reason:
            fields.append(
                {"name": "Reason", "value": _truncate_field(result.reason), "inline": False}
            )

        embed = {
            "title": title,
            "color": color,
            "fields": fields,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": _FOOTER_TEXT},
        }
        return self.send_payload({"embeds": [embed]})

    def notify_extraction_proposal(self, result: ExtractionProposalResult) -> bool:
        """Send a Discord embed when a reusable module extraction proposal is opened."""
        if result.status in {"no_candidate", "already_proposed"}:
            return False

        if result.status == "proposal_opened":
            color = 0x2ECC71
            title = f"Module Extraction Proposed: {result.repo_full_name}"
        else:
            color = 0x3498DB
            title = f"Dry-Run Extraction Proposal: {result.repo_full_name}"

        fields: list[dict[str, Any]] = [
            {"name": "Status", "value": f"`{result.status}`", "inline": True},
            {"name": "Folder", "value": f"`{result.folder_path or '-'}`", "inline": True},
        ]
        if result.issue_url:
            fields.append(
                {"name": "Proposal Issue", "value": result.issue_url, "inline": False}
            )
        if result.reason:
            fields.append(
                {"name": "Rationale", "value": _truncate_field(result.reason), "inline": False}
            )

        embed = {
            "title": title,
            "color": color,
            "fields": fields,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": _FOOTER_TEXT},
        }
        return self.send_payload({"embeds": [embed]})
