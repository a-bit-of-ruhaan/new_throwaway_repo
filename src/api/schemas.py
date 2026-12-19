"""Pydantic v2 request and response schemas for the local control plane API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TaskChoice = Literal[
    "auto",
    "docs_sync",
    "tests_hygiene",
    "dependency_update",
    "issue_to_code",
]

OsvStatusType = Literal[
    "clean",
    "vulnerable",
    "unknown",
    "check_failed",
    "disabled",
    "not_applicable",
]

WiringStatus = Literal["WIRED", "DECLARED_ONLY"]


class GitSnapshot(BaseModel):
    """Read-only local git repository snapshot."""

    available: bool = False
    branch: str | None = None
    head_sha: str | None = None
    upstream: str | None = None
    ahead: int = 0
    behind: int = 0
    error: str | None = None


class BudgetLimits(BaseModel):
    """Configured daily budget ceilings."""

    max_prs: int
    max_tokens: int
    max_repos: int


class HealthResponse(BaseModel):
    """Response for GET /api/health (--check equivalent)."""

    status: Literal["ok", "degraded"]
    package_version: str
    readme_version_note: str
    env_file_present: bool
    app_env: str
    gemini_model: str
    autonomy_tier: str
    github_token_configured: bool
    gemini_api_key_configured: bool
    discord_webhook_configured: bool
    repos_count: int
    paused_count: int
    docker_healthy: bool
    docker_error: str | None = None
    budgets: BudgetLimits
    git: GitSnapshot
    control_token_required: bool = False


class StatusResponse(BaseModel):
    """Response for GET /api/status (--status equivalent)."""

    usage_date: str
    day_boundary_note: str
    prs_opened: int
    max_prs: int
    tokens_spent: int
    max_tokens: int
    repos_created: int
    max_repos: int
    active_locks_count: int
    state_db_path: str
    single_flight_active_run_id: str | None = None
    backend: str = "sqlite-wal"
    batch_running: bool = False
    per_repo: list[dict[str, Any]] = Field(default_factory=list)
    active_locks: list[dict[str, Any]] = Field(default_factory=list)


class UnimplementedFlagInfo(BaseModel):
    """Explicit disclosure for CLI flags accepted by parser but not wired."""

    flag: str
    status: Literal["UNIMPLEMENTED_NO_OP"] = "UNIMPLEMENTED_NO_OP"
    note: str


class AuditResponse(BaseModel):
    """Response for GET /api/audit separating static summary from live probes."""

    static_summary: str
    static_label: str = "Static implementation summary (matches `python -m src.main --audit`)"
    unimplemented_cli_flags: list[UnimplementedFlagInfo]
    live_probes: dict[str, Any]


class RepoLockInfo(BaseModel):
    """SQLite repository_locks row state."""

    locked: bool = False
    owner_token: str | None = None
    acquired_at: float | None = None
    expires_at: float | None = None
    remaining_seconds: int | None = None
    ttl_display: str | None = None


class RepoLatestRunSummary(BaseModel):
    """Latest persisted run metadata for a repository."""

    run_id: str
    outcome: str
    outcome_detail: str
    task: str
    branch: str
    timestamp: str


class RepoInfo(BaseModel):
    """Allowlisted repository record with pause, lock, and latest run state."""

    id: str
    name: str
    rotation_index: int
    paused: bool
    lock: RepoLockInfo
    latest_run: RepoLatestRunSummary | None = None
    status: str
    notes: str


class ReposListResponse(BaseModel):
    """Response for GET /api/repos."""

    repos: list[RepoInfo]
    lock_warning: str
    storage_path: str


class AddRepoRequest(BaseModel):
    """Request to add an owner/repo entry to OPTED_IN_REPOS."""

    repo: str = Field(min_length=3, max_length=200)


class DiffLineItem(BaseModel):
    """Single line inside a unified diff preview."""

    type: Literal["hunk", "ctx", "add", "del"]
    o: int | str = ""
    n: int | str = ""
    text: str


class DiffFileItem(BaseModel):
    """Changed file with parsed unified diff lines."""

    path: str
    lines: list[DiffLineItem]


class PushGateItem(BaseModel):
    """Single check in the 6-point fail-closed push gate matrix."""

    label: str
    state: Literal["PASS", "FAIL", "SKIP", "BLOCKED"]
    detail: str


class ContextInventory(BaseModel):
    """Prompt context limits and observed sizes."""

    files: int
    max_files: int = 35
    chars: int
    max_chars: int = 45_000
    per_file_cap: int = 6_000
    excluded: str = ".env*, *.pem, *.key, .git/, .venv/, node_modules/, __pycache__/"


class NodeExecutionState(BaseModel):
    """Live or completed state of a single waterfall step."""

    outcome: Literal["IDLE", "PENDING", "RUNNING", "PASS", "FAIL", "SKIPPED", "BLOCKED", "DRY-RUN", "DRAFT"]
    duration: str
    bar_start: int
    bar_width: int
    payload: dict[str, Any] = Field(default_factory=dict)


class RunRecord(BaseModel):
    """Persisted run summary + waterfall trace + diff + push gate matrix."""

    id: str
    repo: str
    scope: Literal["repo", "all"] = "repo"
    task: TaskChoice
    outcome: Literal["PASS", "FAIL", "BLOCKED", "DRAFT", "DRY-RUN", "RUNNING", "CANCELLED"]
    outcome_detail: str
    status: str
    branch: str
    tier: str
    dry_run: bool
    inspect_only: bool
    no_notify: bool
    max_retries: int
    scaffold_ideas: bool = False
    propose_extractions: bool = False
    edits_count: int = 0
    diff_lines: int = 0
    tokens: int = 0
    duration: str = "0.0s"
    timestamp: str
    osv_status: OsvStatusType = "unknown"
    osv_detail: str = ""
    context: ContextInventory
    push_gate: list[PushGateItem] = Field(default_factory=list)
    files: list[DiffFileItem] = Field(default_factory=list)
    node_states: dict[str, NodeExecutionState] = Field(default_factory=dict)
    pr_url: str | None = None
    pr_number: int | None = None


class DispatchRunRequest(BaseModel):
    """Request body for POST /api/runs."""

    scope: Literal["repo", "all"] = "repo"
    repo: str | None = None
    task: TaskChoice = "auto"
    dry_run: bool = True
    inspect_only: bool = False
    no_notify: bool = False
    max_retries: int = Field(default=3, ge=1, le=10)
    scaffold_ideas: bool = False
    propose_extractions: bool = False


class ConfigFieldView(BaseModel):
    """Single configuration field with wiring honesty and redacted secret handling."""

    key: str
    tab: Literal["core", "sandbox", "budgets", "notify", "danger"]
    type: Literal["text", "number", "select", "boolean", "secret"]
    value: Any
    default: Any
    options: list[str] = Field(default_factory=list)
    step: str | None = None
    wiring_status: WiringStatus
    hint: str
    is_secret: bool = False
    is_configured: bool | None = None
    requires_typed_confirmation: bool = False
    editable: bool = True


class ConfigResponse(BaseModel):
    """Response for GET /api/config."""

    env_file_present: bool
    persistence_target: str
    fields: list[ConfigFieldView]
    secrets_presence: dict[str, bool]
    unimplemented_cli_flags: list[UnimplementedFlagInfo]


class PatchConfigRequest(BaseModel):
    """Request for PATCH /api/config."""

    updates: dict[str, Any] = Field(default_factory=dict)
    confirmation_phrase: str | None = None


class EnvExportResponse(BaseModel):
    """Response for GET /api/config/env-export (secrets always redacted)."""

    filename: str = ".env.redacted"
    content: str


class ReadinessItem(BaseModel):
    """Single P0 production readiness item."""

    id: str
    title: str
    detail: str
    done: bool = False


class ReadinessResponse(BaseModel):
    """Response for GET /api/readiness."""

    items: list[ReadinessItem]
    done_count: int
    total_count: int


class PatchReadinessRequest(BaseModel):
    """Request for PATCH /api/readiness."""

    id: str
    done: bool


class LogEntry(BaseModel):
    """Single redacted log line."""

    id: str
    ts: str
    level: str
    mod: str
    msg: str


class TestNotifyResponse(BaseModel):
    """Response for POST /api/notifications/test."""

    ok: bool
    detail: str


class GitHubRepoPermissions(BaseModel):
    """Repository permission flags returned by GitHub API."""

    admin: bool = False
    maintain: bool = False
    push: bool = False
    pull: bool = True


class GitHubAccountRepo(BaseModel):
    """Single repository from the authenticated user's GitHub account."""

    full_name: str
    name: str
    owner: str
    private: bool
    fork: bool
    archived: bool
    default_branch: str
    language: str | None = None
    open_issues_count: int = 0
    pushed_at: str | None = None
    html_url: str
    permissions: GitHubRepoPermissions = Field(default_factory=GitHubRepoPermissions)
    opted_in: bool = False
    paused: bool = False
    locked: bool = False


class GitHubReposResponse(BaseModel):
    """Response for GET /api/github/repos."""

    connected: bool
    login: str | None = None
    scopes: list[str] = Field(default_factory=list)
    token_kind: Literal["missing", "classic_pat", "fine_grained_pat", "other"] = "missing"
    rate_limit_remaining: int | None = None
    rate_limit_limit: int | None = None
    error: str | None = None
    repos: list[GitHubAccountRepo] = Field(default_factory=list)


class GitHubTokenInfoResponse(BaseModel):
    """Response for GET /api/github/token-info (never returns raw token)."""

    configured: bool
    valid: bool
    login: str | None = None
    token_kind: Literal["missing", "classic_pat", "fine_grained_pat", "other"] = "missing"
    scopes: list[str] = Field(default_factory=list)
    rate_limit_remaining: int | None = None
    rate_limit_limit: int | None = None
    error: str | None = None


class WorkflowPermissionsConfig(BaseModel):
    """GitHub Actions workflow permissions block."""

    contents: Literal["read", "write"] = "write"
    pull_requests: Literal["read", "write"] = "write"
    issues: Literal["read", "write"] = "write"


class WorkflowScheduleResponse(BaseModel):
    """Parsed `.github/workflows/agent_cron.yml` schedule and permissions."""

    exists: bool
    path: str = ".github/workflows/agent_cron.yml"
    cron: str = "0 3 * * *"
    utc_hour: int = 3
    utc_minute: int = 0
    permissions: WorkflowPermissionsConfig = Field(default_factory=WorkflowPermissionsConfig)
    timeout_minutes: int = 30
    manual_default_dry_run: bool = True
    scheduled_dry_run: bool = False
    current_branch: str | None = None
    on_default_branch: bool = False
    origin_repo: str | None = None
    cloud_readiness_notes: list[str] = Field(default_factory=list)


class PatchWorkflowRequest(BaseModel):
    """Request for PATCH /api/workflow."""

    utc_hour: int = Field(ge=0, le=23)
    utc_minute: int = Field(ge=0, le=59)
    permissions: WorkflowPermissionsConfig
    timeout_minutes: int = Field(default=30, ge=5, le=60)
    manual_default_dry_run: bool = True
    scheduled_dry_run: bool = False


class GitHubSyncResultItem(BaseModel):
    """Outcome of syncing one GitHub Actions repository variable."""

    name: str
    ok: bool
    detail: str


class GitHubSyncResponse(BaseModel):
    """Response for POST /api/workflow/sync-github."""

    ok: bool
    target_repo: str | None = None
    results: list[GitHubSyncResultItem] = Field(default_factory=list)
    error: str | None = None


class TriggerWorkflowRequest(BaseModel):
    """Request for POST /api/workflow/trigger."""

    ref: str = "main"
    repo: str | None = None
    task: TaskChoice = "auto"
    dry_run: bool = True
    inspect_only: bool = False
    scaffold_ideas: bool = False
    propose_extractions: bool = False


class TriggerWorkflowResponse(BaseModel):
    """Response for POST /api/workflow/trigger."""

    ok: bool
    target_repo: str | None = None
    detail: str


class HealthLiveResponse(BaseModel):
    """Response for GET /api/health/live."""

    status: Literal["alive"] = "alive"
    version: str


class HealthReadyResponse(BaseModel):
    """Response for GET /api/health/ready."""

    status: Literal["ready", "degraded"]
    database: bool
    backend: str
    docker_healthy: bool
    batch_running: bool


class TriggerBatchRequest(BaseModel):
    """Request body for POST /api/runs/trigger."""

    repos: list[str] | None = None
    task: TaskChoice = "auto"
    dry_run: bool = True
    inspect_only: bool = False
    resume: bool = True
    no_notify: bool = False
    max_runtime_seconds: int | None = Field(default=None, ge=60, le=86_400)


class TriggerBatchResponse(BaseModel):
    """Response for POST /api/runs/trigger."""

    accepted: bool
    dry_run: bool
    resume: bool


class BatchesResponse(BaseModel):
    """Response for GET /api/batches."""

    batches: list[dict[str, Any]] = Field(default_factory=list)


class LocksListResponse(BaseModel):
    """Response for GET /api/locks."""

    locks: list[dict[str, Any]] = Field(default_factory=list)
