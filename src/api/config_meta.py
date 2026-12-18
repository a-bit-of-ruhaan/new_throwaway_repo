"""Centralized metadata mapping `src/config.py` fields to UI tabs, wiring status, and redaction rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from src.api.schemas import ConfigFieldView, UnimplementedFlagInfo, WiringStatus
from src.config import Settings


@dataclass(frozen=True)
class FieldSpec:
    """Metadata descriptor for one Settings attribute."""

    key: str
    attr: str
    tab: Literal["core", "sandbox", "budgets", "notify", "danger"]
    field_type: Literal["text", "number", "select", "boolean", "secret"]
    wiring_status: WiringStatus
    hint: str
    default: Any
    options: tuple[str, ...] = ()
    step: str | None = None
    is_secret: bool = False
    requires_typed_confirmation: bool = False
    editable: bool = True


CONFIG_FIELD_SPECS: tuple[FieldSpec, ...] = (
    # Core & Models
    FieldSpec("APP_ENV", "app_env", "core", "select", "WIRED", "Runtime environment", "development", ("development", "staging", "production")),
    FieldSpec("LOG_LEVEL", "log_level", "core", "select", "WIRED", "Structured JSON log level", "INFO", ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")),
    FieldSpec("GEMINI_MODEL", "gemini_model", "core", "text", "WIRED", "Gemini 4 model (temperature unset; reads response.text)", "gemini-4-hydrogen"),
    FieldSpec("AUTONOMY_TIER", "autonomy_tier", "core", "select", "WIRED", "Default: pr_review_required", "pr_review_required", ("read_only", "pr_review_required", "auto_merge_safe")),
    FieldSpec("AI_READY_LABEL", "ai_ready_label", "core", "text", "WIRED", "Issue-to-code discovery label", "ai-ready"),
    FieldSpec("AGENT_MAX_RETRIES", "agent_max_retries", "core", "number", "WIRED", "Edit/verification retry cap (1-10)", 3),
    FieldSpec("STATE_DB_PATH", "state_db_path", "core", "text", "WIRED", "SQLite budgets & locks path (local fallback when DATABASE_URL unset)", "data/agent_state.db"),
    FieldSpec("WORKSPACE_DIR", "workspace_dir", "core", "text", "WIRED", "Local clone workspace directory", ".workspaces"),
    FieldSpec("REPORTS_DIR", "reports_dir", "core", "text", "WIRED", "Batch JSON/Markdown report directory", "data/reports"),
    # Sandbox & Limits
    FieldSpec("SANDBOX_TIMEOUT_SECONDS", "sandbox_timeout_seconds", "sandbox", "number", "WIRED", "Range: 5-600s per command", 120),
    FieldSpec("SANDBOX_MEM_LIMIT", "sandbox_mem_limit", "sandbox", "text", "WIRED", "Docker --memory cap (e.g. 512m, 1g)", "512m"),
    FieldSpec("SANDBOX_CPUS", "sandbox_cpus", "sandbox", "number", "WIRED", "Range: 0.25-4.0 CPUs", 1.0, step="0.25"),
    FieldSpec("SANDBOX_PIDS_LIMIT", "sandbox_pids_limit", "sandbox", "number", "WIRED", "Range: 16-512 PIDs", 128),
    FieldSpec("SANDBOX_MAX_OUTPUT_BYTES", "sandbox_max_output_bytes", "sandbox", "number", "WIRED", "Captured stdout/stderr byte cap (1024-262144)", 32768),
    FieldSpec("SANDBOX_PYTHON_IMAGE", "sandbox_python_image", "sandbox", "text", "WIRED", "Docker Python verification image", "python:3.12-slim"),
    FieldSpec("SANDBOX_NODE_IMAGE", "sandbox_node_image", "sandbox", "text", "WIRED", "Node sandbox runs without network npm install", "node:22-slim"),
    FieldSpec("TIER2_MAX_DIFF_LINES", "tier2_max_diff_lines", "sandbox", "number", "WIRED", "Diffs above threshold route to Tier 3 Draft (10-1000)", 120),
    # Budgets & Scheduling
    FieldSpec("MAX_PRS_PER_DAY", "max_prs_per_run", "budgets", "number", "WIRED", "Atomic PR reservation (1-50, UTC day)", 3),
    FieldSpec("MAX_TOKENS_PER_DAY", "max_tokens_per_run", "budgets", "number", "WIRED", "Daily token accounting ceiling (1000-5000000)", 150000),
    FieldSpec("MAX_REPOS_PER_DAY", "max_repos_per_day", "budgets", "number", "WIRED", "New-repo creation quota (1-5, not inspection cap)", 1),
    FieldSpec("MAX_GLOBAL_RUNTIME_SECONDS", "max_global_runtime_seconds", "budgets", "number", "WIRED", "Hard batch runtime deadline in seconds (overridable via --max-runtime)", 1800),
    FieldSpec("MAX_REPO_RUNTIME_SECONDS", "max_repo_runtime_seconds", "budgets", "number", "WIRED", "Per-repository execution deadline with Docker container reap on timeout", 600),
    FieldSpec("MAX_TASKS_EVALUATED_PER_REPO", "max_tasks_evaluated_per_repo", "budgets", "number", "WIRED", "Per-repo daily evaluated task cap and issue inspection cap", 10),
    FieldSpec("MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY", "max_tasks_implemented_per_repo_per_day", "budgets", "number", "WIRED", "Per-repo daily implemented task quota enforced by StateStore", 3),
    FieldSpec("MAX_PRS_PER_REPO_PER_DAY", "max_prs_per_repo_per_day", "budgets", "number", "WIRED", "Per-repo daily PR quota enforced by StateStore", 2),
    FieldSpec("LOCK_TTL_SECONDS", "lock_ttl_seconds", "budgets", "number", "WIRED", "Distributed repo lock lease TTL in seconds (renewed via 60s heartbeats)", 900),
    FieldSpec("SCHEDULER_ENABLED", "scheduler_enabled", "budgets", "boolean", "WIRED", "Enable built-in async UTC daily scheduler in control plane", False),
    FieldSpec("SCHEDULER_UTC_HOUR", "scheduler_utc_hour", "budgets", "number", "WIRED", "Daily UTC scheduler trigger hour (0-23)", 3),
    FieldSpec("SCHEDULER_UTC_MINUTE", "scheduler_utc_minute", "budgets", "number", "WIRED", "Daily UTC scheduler trigger minute (0-59)", 17),
    FieldSpec("SCHEDULED_DRY_RUN", "scheduled_dry_run", "budgets", "boolean", "WIRED", "Run built-in scheduled batches in dry-run mode", False),
    FieldSpec("MAX_CI_MONITOR_SECONDS", "max_ci_monitor_seconds", "budgets", "number", "WIRED", "Bounded CI check polling window for Tier 2 auto-merge (seconds)", 900),
    FieldSpec("MAX_CONCURRENT_REPOSITORIES", "max_concurrent_repositories", "budgets", "number", "WIRED", "Bounded concurrent repository workers in batch orchestrator (1-10)", 1),
    # Optional, Secrets & Notifications
    FieldSpec("DATABASE_URL", "database_url", "notify", "secret", "WIRED", "PostgreSQL DSN for cloud distributed state (falls back to SQLite WAL when unset)", None, is_secret=True, editable=True),
    FieldSpec("GITHUB_TOKEN", "github_token", "notify", "secret", "WIRED", "GitHub API & git credential (write-only; always redacted)", None, is_secret=True, editable=True),
    FieldSpec("GEMINI_API_KEY", "gemini_api_key", "notify", "secret", "WIRED", "Primary Gemini API key (write-only; always redacted)", None, is_secret=True, editable=True),
    FieldSpec("GEMINI_API_KEY_BACKUP_1", "gemini_api_key_backup_1", "notify", "secret", "WIRED", "Backup Gemini key #1 (automatic failover on quota/rate-limit)", None, is_secret=True, editable=True),
    FieldSpec("GEMINI_API_KEY_BACKUP_2", "gemini_api_key_backup_2", "notify", "secret", "WIRED", "Backup Gemini key #2 (automatic failover on quota/rate-limit)", None, is_secret=True, editable=True),
    FieldSpec("GEMINI_API_KEY_BACKUP_3", "gemini_api_key_backup_3", "notify", "secret", "WIRED", "Backup Gemini key #3 (automatic failover on quota/rate-limit)", None, is_secret=True, editable=True),
    FieldSpec("GEMINI_API_KEY_BACKUP_4", "gemini_api_key_backup_4", "notify", "secret", "WIRED", "Backup Gemini key #4 (automatic failover on quota/rate-limit)", None, is_secret=True, editable=True),
    FieldSpec("DISCORD_WEBHOOK_URL", "discord_webhook_url", "notify", "secret", "WIRED", "Discord webhook URL (write-only; always redacted)", None, is_secret=True, editable=True),
    FieldSpec("NOTIFICATION_TIMEOUT_SECONDS", "notification_timeout_seconds", "notify", "number", "WIRED", "Range: 2-30s", 10.0),
    FieldSpec("NOTIFY_ON_NO_ACTION", "notify_on_no_action", "notify", "boolean", "WIRED", "Send Discord alerts for no_action runs (default false)", False),
    FieldSpec("ENABLE_OSV_CHECK", "enable_osv_check", "notify", "boolean", "WIRED", "Query OSV API; errors explicitly surface as check_failed/unknown", True),
    FieldSpec("IDEAS_REPO", "ideas_repo", "notify", "text", "WIRED", "Validated owner/repo format for --scaffold-ideas", ""),
    FieldSpec("IDEAS_APPROVED_LABEL", "ideas_approved_label", "notify", "text", "WIRED", "Approval label for idea issues", "scaffold-approved"),
    FieldSpec("NEW_REPOS_PRIVATE_BY_DEFAULT", "new_repos_private_by_default", "notify", "boolean", "WIRED", "New scaffolded repositories default to private", True),
    # Danger Zone
    FieldSpec("AUTO_MERGE_TIER_2", "auto_merge_tier_2", "danger", "boolean", "WIRED", "Requires explicit typed confirmation + passing CI checks", False, requires_typed_confirmation=True),
    FieldSpec("ALLOW_REPO_CREATION", "allow_repo_creation", "danger", "boolean", "WIRED", "Scaffolds new repos via auto_init=True + ai/scaffold-* Draft PR (never pushes main)", False, requires_typed_confirmation=True),
)

SPECS_BY_KEY: dict[str, FieldSpec] = {spec.key: spec for spec in CONFIG_FIELD_SPECS}

DANGER_CONFIRMATION_KEYS: frozenset[str] = frozenset({"AUTO_MERGE_TIER_2", "ALLOW_REPO_CREATION"})

UNIMPLEMENTED_CLI_FLAGS: list[UnimplementedFlagInfo] = []


def _is_secret_configured(settings: Settings, attr: str) -> bool:
    raw = getattr(settings, attr, None)
    if raw is None:
        return False
    if hasattr(raw, "get_secret_value"):
        return bool(raw.get_secret_value().strip())
    return bool(str(raw).strip())


def build_config_fields(settings: Settings) -> list[ConfigFieldView]:
    """Serialize Settings into redacted UI field descriptors."""
    views: list[ConfigFieldView] = []
    for spec in CONFIG_FIELD_SPECS:
        raw_val = getattr(settings, spec.attr)
        if spec.is_secret:
            configured = _is_secret_configured(settings, spec.attr)
            display_val = "[REDACTED]" if configured else ""
        elif raw_val is None:
            configured = None
            display_val = ""
        else:
            configured = None
            display_val = str(raw_val) if spec.field_type == "text" else raw_val
        views.append(
            ConfigFieldView(
                key=spec.key,
                tab=spec.tab,
                type=spec.field_type,
                value=display_val,
                default=spec.default,
                options=list(spec.options),
                step=spec.step,
                wiring_status=spec.wiring_status,
                hint=spec.hint,
                is_secret=spec.is_secret,
                is_configured=configured,
                requires_typed_confirmation=spec.requires_typed_confirmation,
                editable=spec.editable,
            )
        )
    return views


def build_secrets_presence(settings: Settings) -> dict[str, bool]:
    """Return boolean configuration presence for all secret fields."""
    return {
        "GITHUB_TOKEN": _is_secret_configured(settings, "github_token"),
        "GEMINI_API_KEY": _is_secret_configured(settings, "gemini_api_key"),
        "GEMINI_API_KEY_BACKUP_1": _is_secret_configured(settings, "gemini_api_key_backup_1"),
        "GEMINI_API_KEY_BACKUP_2": _is_secret_configured(settings, "gemini_api_key_backup_2"),
        "GEMINI_API_KEY_BACKUP_3": _is_secret_configured(settings, "gemini_api_key_backup_3"),
        "GEMINI_API_KEY_BACKUP_4": _is_secret_configured(settings, "gemini_api_key_backup_4"),
        "DISCORD_WEBHOOK_URL": _is_secret_configured(settings, "discord_webhook_url"),
        "CONTROL_PLANE_TOKEN": _is_secret_configured(settings, "control_plane_token"),
        "DATABASE_URL": _is_secret_configured(settings, "database_url"),
    }


def render_redacted_env(settings: Settings) -> str:
    """Render `.env` export with all secrets strictly masked as `[REDACTED]`."""
    lines: list[str] = [
        "# autonomous-github-repo-maintainer v0.2.0 (.env — Secrets Redacted)",
        "GITHUB_TOKEN=[REDACTED]",
        "GEMINI_API_KEY=[REDACTED]",
        "GEMINI_API_KEY_BACKUP_1=[REDACTED]",
        "GEMINI_API_KEY_BACKUP_2=[REDACTED]",
        "GEMINI_API_KEY_BACKUP_3=[REDACTED]",
        "GEMINI_API_KEY_BACKUP_4=[REDACTED]",
        "DISCORD_WEBHOOK_URL=[REDACTED]",
        "DATABASE_URL=[REDACTED]",
        "",
        f"APP_ENV={settings.app_env}",
        f"LOG_LEVEL={settings.log_level}",
        f"GEMINI_MODEL={settings.gemini_model}",
        f"AUTONOMY_TIER={settings.autonomy_tier}",
        f"OPTED_IN_REPOS={','.join(settings.repo_list)}",
        f"PAUSED_REPOS={','.join(settings.paused_repos)}",
        f"AI_READY_LABEL={settings.ai_ready_label}",
        f"AGENT_MAX_RETRIES={settings.agent_max_retries}",
        f"STATE_DB_PATH={settings.state_db_path or 'data/agent_state.db'}",
        f"WORKSPACE_DIR={settings.workspace_dir}",
        f"SANDBOX_TIMEOUT_SECONDS={settings.sandbox_timeout_seconds}",
        f"SANDBOX_MEM_LIMIT={settings.sandbox_mem_limit}",
        f"SANDBOX_CPUS={settings.sandbox_cpus}",
        f"SANDBOX_PIDS_LIMIT={settings.sandbox_pids_limit}",
        f"SANDBOX_MAX_OUTPUT_BYTES={settings.sandbox_max_output_bytes}",
        f"SANDBOX_PYTHON_IMAGE={settings.sandbox_python_image}",
        f"SANDBOX_NODE_IMAGE={settings.sandbox_node_image}",
        f"MAX_PRS_PER_DAY={settings.max_prs_per_run}",
        f"MAX_TOKENS_PER_DAY={settings.max_tokens_per_run}",
        f"MAX_REPOS_PER_DAY={settings.max_repos_per_day}",
        f"TIER2_MAX_DIFF_LINES={settings.tier2_max_diff_lines}",
        f"NOTIFICATION_TIMEOUT_SECONDS={settings.notification_timeout_seconds}",
        f"NOTIFY_ON_NO_ACTION={str(settings.notify_on_no_action).lower()}",
        f"ENABLE_OSV_CHECK={str(settings.enable_osv_check).lower()}",
        f"IDEAS_REPO={settings.ideas_repo or ''}",
        f"IDEAS_APPROVED_LABEL={settings.ideas_approved_label}",
        f"AUTO_MERGE_TIER_2={str(settings.auto_merge_tier_2).lower()}",
        f"ALLOW_REPO_CREATION={str(settings.allow_repo_creation).lower()}",
    ]
    return "\n".join(lines)
