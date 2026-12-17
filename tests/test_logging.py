"""Unit tests for structured logging and secret redaction."""

from __future__ import annotations

import json
import logging

from src.logging_config import StructuredJsonFormatter, redact_secrets


def test_redact_secrets_masks_tokens_and_webhooks() -> None:
    """Ensure GitHub tokens, Google API keys, and Discord webhooks are redacted."""
    sample = (
        "token=ghp_1234567890abcdefghij1234567890 "
        "key=AIzaSyDummyKeyValue123456789012345 "
        "hook=https://discord.com/api/webhooks/123456789/abcdef_token"
    )
    redacted = redact_secrets(sample)
    assert "ghp_" not in redacted
    assert "AIza" not in redacted
    assert "discord.com/api/webhooks" not in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_GOOGLE_API_KEY]" in redacted
    assert "[REDACTED_DISCORD_WEBHOOK]" in redacted


def test_structured_json_formatter_emits_valid_json_with_redaction() -> None:
    """Verify formatter produces JSON and redacts extra fields."""
    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="maintainer.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="guard checked for %s",
        args=("repo",),
        exc_info=None,
    )
    record.token_leak = "ghp_1234567890abcdefghij1234567890"
    formatted = formatter.format(record)
    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["message"] == "guard checked for repo"
    assert parsed["token_leak"] == "[REDACTED_GITHUB_TOKEN]"
