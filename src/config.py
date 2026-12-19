"""Centralized Pydantic Settings configuration for Autonomous GitHub Repo Maintainer."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_MEM_LIMIT_PATTERN = re.compile(r"^\d+[kmgKMG]$")
_IDEAS_REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_DISCORD_WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
)


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_env: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # GitHub & Notifications (Phase 3 & 5)
    github_token: SecretStr | None = None
    github_opted_in_repos: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias=AliasChoices("opted_in_repos", "github_opted_in_repos"),
    )
    discord_webhook_url: str | None = None
    notify_on_no_action: bool = False
    notification_timeout_seconds: float = Field(default=10.0, ge=2.0, le=30.0)

    # Gemini 4 / LangChain (Phase 4)
    gemini_api_key: SecretStr | None = None
    gemini_api_key_backup_1: SecretStr | None = None
    gemini_api_key_backup_2: SecretStr | None = None
    gemini_api_key_backup_3: SecretStr | None = None
    gemini_api_key_backup_4: SecretStr | None = None
    gemini_model: str = "gemini-4-hydrogen"
    autonomy_tier: Literal["read_only", "pr_review_required", "auto_merge_safe"] = (
        "pr_review_required"
    )

    # Branch protection
    protected_branches: tuple[str, ...] = ("main", "master")

    # Phase 2: Docker Sandbox guardrails
    sandbox_timeout_seconds: int = Field(default=120, ge=5, le=600)
    sandbox_mem_limit: str = "512m"
    sandbox_cpus: float = Field(default=1.0, ge=0.25, le=4.0)
    sandbox_pids_limit: int = Field(default=128, ge=16, le=512)
    sandbox_max_output_bytes: int = Field(default=32_768, ge=1024, le=262_144)
    sandbox_python_image: str = "python:3.12-slim"
    sandbox_node_image: str = "node:22-slim"

    # Phase 3: GitHub Automation & Tiered Autonomy
    git_author_name: str = "Repo Maintainer Agent"
    git_author_email: str = "agent@repo-maintainer.local"
    ai_ready_label: str = "ai-ready"
    tier2_max_diff_lines: int = Field(default=120, ge=10, le=1000)

    # Phase 4: LangGraph Agent Loop
    workspace_dir: Path = Field(default=Path(".workspaces"))
    reports_dir: Path = Field(default=Path("data/reports"))
    max_prs_per_run: int = Field(
        default=3,
        ge=1,
        le=50,
        validation_alias=AliasChoices("max_prs_per_day", "max_prs_per_run"),
    )
    max_tokens_per_run: int = Field(
        default=150_000,
        ge=1000,
        le=5_000_000,
        validation_alias=AliasChoices("max_tokens_per_day", "max_tokens_per_run"),
    )
    agent_max_retries: int = Field(default=3, ge=1, le=10)
    auto_merge_tier_2: bool = False
    max_tasks_evaluated_per_repo: int = Field(default=10, ge=1, le=100)
    max_tasks_implemented_per_repo_per_day: int = Field(default=3, ge=1, le=20)
    max_prs_per_repo_per_day: int = Field(default=2, ge=1, le=20)
    max_global_runtime_seconds: int = Field(default=1_800, ge=60, le=86_400)
    max_repo_runtime_seconds: int = Field(default=600, ge=30, le=7_200)
    max_concurrent_repositories: int = Field(default=1, ge=1, le=10)
    max_ci_monitor_seconds: int = Field(default=900, ge=60, le=7_200)
    lock_ttl_seconds: int = Field(default=900, ge=120, le=7_200)
    paused_repos: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Phase 6: Dependencies, Ideas Scaffolder, Storage & Built-in Scheduler
    ideas_repo: str | None = None
    ideas_approved_label: str = "scaffold-approved"
    allow_repo_creation: bool = False
    new_repos_private_by_default: bool = True
    max_repos_per_day: int = Field(default=1, ge=1, le=5)
    enable_osv_check: bool = True
    database_url: SecretStr | None = None
    state_db_path: Path | None = None
    control_plane_token: SecretStr | None = None
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    scheduler_enabled: bool = False
    scheduler_utc_hour: int = Field(default=3, ge=0, le=23)
    scheduler_utc_minute: int = Field(default=17, ge=0, le=59)
    scheduled_dry_run: bool = False

    @property
    def repo_list(self) -> list[str]:
        """Return opted-in repositories configured for automated maintenance."""
        return list(self.github_opted_in_repos)

    @property
    def gemini_api_keys(self) -> list[str]:
        """Return ordered, deduplicated non-empty Gemini API keys (primary + up to 4 backups)."""
        candidates = (
            self.gemini_api_key,
            self.gemini_api_key_backup_1,
            self.gemini_api_key_backup_2,
            self.gemini_api_key_backup_3,
            self.gemini_api_key_backup_4,
        )
        keys: list[str] = []
        seen: set[str] = set()
        for item in candidates:
            if item is None:
                continue
            val = item.get_secret_value().strip()
            if val and val not in seen:
                seen.add(val)
                keys.append(val)
        return keys

    @field_validator("github_opted_in_repos", mode="before")
    @classmethod
    def _validate_opted_in_repos(cls, value: object) -> list[str]:
        """Parse OPTED_IN_REPOS from empty string, JSON array, CSV string, or list."""
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return []
            if cleaned.startswith("["):
                parsed = json.loads(cleaned)
                if not isinstance(parsed, list):
                    raise ValueError("OPTED_IN_REPOS JSON value must be a list of 'owner/repo'.")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in cleaned.split(",") if item.strip()]
        raise ValueError("OPTED_IN_REPOS must be a list, JSON array, or comma-separated string.")

    @field_validator("state_db_path", "database_url", mode="before")
    @classmethod
    def _validate_empty_optional(cls, value: object) -> object:
        """Coerce empty string STATE_DB_PATH='' or DATABASE_URL='' to None."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("paused_repos", "cors_allowed_origins", mode="before")
    @classmethod
    def _validate_paused_repos(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return []
            if cleaned.startswith("["):
                parsed = json.loads(cleaned)
                if not isinstance(parsed, list):
                    raise ValueError("PAUSED_REPOS JSON value must be a list.")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in cleaned.split(",") if item.strip()]
        raise ValueError("PAUSED_REPOS must be a list or comma-separated string.")

    @field_validator("ideas_repo", mode="before")
    @classmethod
    def _validate_ideas_repo(cls, value: str | None) -> str | None:
        """Strip whitespace, coerce empty string to None, and validate `owner/repo` format."""
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not _IDEAS_REPO_PATTERN.match(cleaned):
            raise ValueError("ideas_repo must be formatted as 'owner/repo'.")
        return cleaned

    @field_validator("discord_webhook_url", mode="before")
    @classmethod
    def _validate_discord_webhook_url(cls, value: str | None) -> str | None:
        """Strip whitespace, coerce empty string to None, and enforce Discord webhook URLs."""
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not cleaned.startswith(_DISCORD_WEBHOOK_PREFIXES):
            raise ValueError(
                "discord_webhook_url must start with 'https://discord.com/api/webhooks/' "
                "or 'https://discordapp.com/api/webhooks/'."
            )
        return cleaned

    @field_validator("sandbox_mem_limit")
    @classmethod
    def _validate_sandbox_mem_limit(cls, value: str) -> str:
        """Ensure Docker memory limit uses `<digits><unit>` format (e.g., `512m`)."""
        if not _MEM_LIMIT_PATTERN.match(value):
            raise ValueError(
                "sandbox_mem_limit must match '^\\d+[kmgKMG]$' (e.g. '512m', '1g')"
            )
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
