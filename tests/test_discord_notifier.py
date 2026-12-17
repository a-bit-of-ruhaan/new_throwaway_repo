"""Unit tests for Discord webhook validation, embed builders, and DiscordNotifier."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from src.agent.schemas import AgentRunSummary
from src.config import Settings
from src.notifications import (
    DiscordNotifier,
    build_batch_digest_embed,
    build_run_embed,
)

_TEST_WEBHOOK = "https://discord.com/api/webhooks/1234567890/super_secret_webhook_token"


def test_settings_discord_webhook_validation_and_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate Discord webhook URLs, empty->None coercion, and workflow env aliases."""
    s_valid = Settings(_env_file=None, discord_webhook_url=f"  {_TEST_WEBHOOK}  ")
    assert s_valid.discord_webhook_url == _TEST_WEBHOOK

    s_legacy = Settings(
        _env_file=None,
        discord_webhook_url="https://discordapp.com/api/webhooks/999/abc_token",
    )
    assert s_legacy.discord_webhook_url == "https://discordapp.com/api/webhooks/999/abc_token"

    s_empty = Settings(_env_file=None, discord_webhook_url="   ")
    assert s_empty.discord_webhook_url is None

    with pytest.raises(ValidationError):
        Settings(_env_file=None, discord_webhook_url="https://evil.example.com/hook")

    monkeypatch.setenv("OPTED_IN_REPOS", '["acme/demo"]')
    monkeypatch.setenv("MAX_PRS_PER_DAY", "5")
    monkeypatch.setenv("MAX_TOKENS_PER_DAY", "150000")
    s_env = Settings(_env_file=None)
    assert s_env.repo_list == ["acme/demo"]
    assert s_env.max_prs_per_run == 5
    assert s_env.max_tokens_per_run == 150_000


def test_build_run_embed_colors_titles_and_truncation() -> None:
    """Verify embed colors, titles, PR links, and safe Reason truncation."""
    pr_embed = build_run_embed(
        AgentRunSummary(
            repo_full_name="acme/demo",
            status="pr_opened",
            task_category="docs_sync",
            branch_name="ai/docs-2026-12-17",
            pr_url="https://github.com/acme/demo/pull/10",
            pr_number=10,
            draft=False,
            attempts=1,
            tokens_spent=900,
            reason="Updated README",
        )
    )
    assert pr_embed["color"] == 0x2ECC71
    assert pr_embed["title"] == "PR Opened: acme/demo"
    assert any(
        f["name"] == "Pull Request" and "[#10](https://github.com/acme/demo/pull/10)" in f["value"]
        for f in pr_embed["fields"]
    )
    assert pr_embed["footer"]["text"] == "Autonomous GitHub Repo Maintainer"

    draft_embed = build_run_embed(
        AgentRunSummary(repo_full_name="acme/demo", status="pr_opened", draft=True)
    )
    assert draft_embed["color"] == 0xF39C12
    assert draft_embed["title"] == "Draft PR Needs Approval: acme/demo"

    dry_embed = build_run_embed(
        AgentRunSummary(repo_full_name="acme/demo", status="dry_run_passed")
    )
    assert dry_embed["color"] == 0x3498DB
    assert dry_embed["title"] == "Dry Run Passed: acme/demo"

    secret_embed = build_run_embed(
        AgentRunSummary(repo_full_name="acme/demo", status="blocked_secret")
    )
    assert secret_embed["color"] == 0xC0392B
    assert secret_embed["title"] == "Blocked — Secret Detected: acme/demo"

    long_reason = "X" * 1500
    fail_embed = build_run_embed(
        AgentRunSummary(
            repo_full_name="acme/demo",
            status="failed_verification",
            reason=long_reason,
        )
    )
    assert fail_embed["color"] == 0xE74C3C
    reason_field = next(f for f in fail_embed["fields"] if f["name"] == "Reason")
    assert len(reason_field["value"]) < 1024
    assert reason_field["value"].endswith("...")


def test_notify_run_respects_notify_on_no_action() -> None:
    """Suppress no_action notifications unless notify_on_no_action=True."""
    calls: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    summary = AgentRunSummary(repo_full_name="acme/demo", status="no_action", reason="Clean")

    quiet_notifier = DiscordNotifier(
        _TEST_WEBHOOK,
        notify_on_no_action=False,
        http_client=client,
    )
    assert quiet_notifier.notify_run(summary) is False
    assert len(calls) == 0

    loud_notifier = DiscordNotifier(
        _TEST_WEBHOOK,
        notify_on_no_action=True,
        http_client=client,
    )
    assert loud_notifier.notify_run(summary) is True
    assert len(calls) == 1


def test_send_payload_204_500_network_error_and_redaction(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Handle 204 success, 500 failure, and network errors without raising or leaking token."""
    ok_client = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(204))
    )
    assert DiscordNotifier(_TEST_WEBHOOK, http_client=ok_client).send_test_message() is True

    err_client = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="Server Error"))
    )
    notifier_500 = DiscordNotifier(_TEST_WEBHOOK, http_client=err_client)
    with caplog.at_level(logging.WARNING, logger="maintainer"):
        assert notifier_500.send_payload({"embeds": []}) is False
    assert "super_secret_webhook_token" not in caplog.text

    def _raise_connect(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    net_client = httpx.Client(transport=httpx.MockTransport(_raise_connect))
    assert DiscordNotifier(_TEST_WEBHOOK, http_client=net_client).send_payload({"embeds": []}) is False
    assert DiscordNotifier(None).send_payload({"embeds": []}) is False


def test_send_payload_429_retries_once_with_clamped_sleep() -> None:
    """Retry once after HTTP 429 using clamped retry_after delay."""
    attempts = 0
    sleeps: list[float] = []

    def _handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, json={"retry_after": 12.5})
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    notifier = DiscordNotifier(
        _TEST_WEBHOOK,
        http_client=client,
        sleep_fn=sleeps.append,
    )

    assert notifier.send_payload({"embeds": [{"title": "retry"}]}) is True
    assert attempts == 2
    assert sleeps == [5.0]


def test_build_batch_digest_embed_and_notify_batch() -> None:
    """Build and deliver batch digest embed with daily budget utilization."""
    payloads: list[dict[str, Any]] = []
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: (
                payloads.append(json.loads(req.content.decode("utf-8"))),
                httpx.Response(204),
            )[1]
        )
    )
    summaries = [
        AgentRunSummary(
            repo_full_name="acme/demo",
            status="pr_opened",
            pr_number=5,
            pr_url="https://github.com/acme/demo/pull/5",
        ),
        AgentRunSummary(repo_full_name="acme/other", status="no_action"),
    ]
    embed = build_batch_digest_embed(summaries, prs_used=1, max_prs=3, tokens_used=1200, max_tokens=150000)
    assert "PRs: 1/3 | Tokens: 1200/150000" in embed["fields"][0]["value"]

    notifier = DiscordNotifier(_TEST_WEBHOOK, http_client=client)
    assert notifier.notify_batch_digest(summaries, 1, 3, 1200, 150000) is True
    assert len(payloads) == 1
