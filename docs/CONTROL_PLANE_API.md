# Control Plane API & Integration Contract

Local-first FastAPI backend (`src/api/`) and Vite + React control plane (`frontend/`) for `autonomous-github-repo-maintainer` (`0.2.0`).

- **Default Bind Address:** `http://127.0.0.1:8000` (never `0.0.0.0`).
- **Allowed CORS Origins:** `http://127.0.0.1:5173`, `http://localhost:5173`.
- **Optional Auth Header:** When `CONTROL_PLANE_TOKEN` is set in environment/`.env`, mutating and sensitive endpoints require `X-Control-Token: <token>`.
- **Cache Control:** All `/api/*` responses include `Cache-Control: no-store`.

## 0. Local Quick Start (Windows PowerShell)

```powershell
# 1. Install FastAPI & Uvicorn extras
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt

# 2. Install frontend dependencies
Push-Location frontend; npm.cmd install; Pop-Location

# 3. Start backend API (127.0.0.1:8000)
.\.venv\Scripts\python.exe -m src.api

# 4. In a second terminal, start Vite frontend (127.0.0.1:5173)
Push-Location frontend; npm.cmd run dev; Pop-Location
```

*(Note: Use `npm.cmd` instead of `npm` if Windows PowerShell script execution policy blocks `npm.ps1`. Python 3.11–3.15 is supported via `.venv\Scripts\python.exe`.)*

---

## 1. UI-to-Backend Mapping (`AgentControlPlane.jsx`)

| UI Panel / Control | Backend Endpoint(s) | Source of Truth / Behavior |
|---|---|---|
| Top Telemetry Bar (`PRs`, `Tokens`, `Docker`, `Mode`, git ref) | `GET /api/health`, `GET /api/status` | Real `BudgetGuard` SQLite counters, `DockerSandboxRunner.health_check()`, local read-only `git` snapshot, `Settings`. |
| Left Rail Bottom Git Snapshot | `GET /api/health` | Local `git rev-parse --abbrev-ref HEAD`, short SHA, ahead/behind vs upstream if present, latest persisted run summary. |
| Run Dispatcher & Execution Waterfall | `POST /api/runs`, `GET /api/runs/{run_id}/stream`, `POST /api/runs/{run_id}/cancel` | Single-flight worker (`MAX_CONCURRENT_REPOSITORIES=1`), LangGraph node stream mapped to the 8 UI steps. Defaults to `dry_run=true`. |
| Diagnostics (`--check`, `--status`, `--audit`, `--test-notify`) | `GET /api/health`, `GET /api/status`, `GET /api/audit`, `POST /api/notifications/test` | Calls real Python helpers (`DockerSandboxRunner`, `BudgetGuard`, `DiscordNotifier`). `--audit` clearly distinguishes static summary vs live probes. |
| Repositories & Locks | `GET /api/repos`, `POST /api/repos`, `POST /api/repos/{owner}/{repo}/pause`, `/unpause`, `/lock/acquire`, `/lock/release` | `OPTED_IN_REPOS`, `PAUSED_REPOS`, SQLite `repository_locks` (2h TTL, non-distributed local warning), latest run per repo. |
| Runs & Diffs + Push Gate + Context + OSV | `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/report?format=json\|md` | Persisted run records under `data/runs/` and reports under `data/reports/`. OSV failures explicitly surface `osv_status: "unknown" \| "check_failed"`. |
| Safety & P0 Readiness | `GET /api/readiness`, `PATCH /api/readiness`, `PATCH /api/config` | 9-item P0 checklist persisted in `data/readiness.json`. Danger Zone toggles require typed `confirmation_phrase` on `PATCH /api/config`. |
| Configuration (`src/config.py`) | `GET /api/config`, `PATCH /api/config`, `GET /api/config/env-export` | Every field tagged `WIRED` vs `DECLARED_ONLY`. Secrets expose `is_configured` + `[REDACTED]` only. |
| Console Log Stream | `GET /api/logs/recent`, `GET /api/runs/{run_id}/stream` | Ring buffer hooked into `maintainer` logger + SSE log events, all sanitized via `redact_secrets()`. |

---

## 2. Endpoints (Prefix: `/api`)

### `GET /api/health`
Equivalent to `--check` plus local git snapshot and environment presence flags.
- **Response (`HealthResponse`):**
  - `status`: `"ok" | "degraded"`
  - `package_version`: `"0.2.0"` (notes `README.md` currently displays `v1.0` — flagged honestly)
  - `env_file_present`: `bool`
  - `app_env`, `gemini_model`, `autonomy_tier`
  - `github_token_configured`: `bool`
  - `gemini_api_key_configured`: `bool`
  - `discord_webhook_configured`: `bool`
  - `repos_count`: `int`, `paused_count`: `int`
  - `docker_healthy`: `bool`
  - `docker_error`: `str | None`
  - `budgets`: `{ max_prs, max_tokens, max_repos }`
  - `git`: `{ available, branch, head_sha, upstream, ahead, behind, error }`
  - `control_token_required`: `bool`

### `GET /api/status`
Live SQLite daily budget snapshot + lock summary.
- **Response (`StatusResponse`):**
  - `usage_date`: `str` (UTC date)
  - `day_boundary_note`: `"Daily quotas reset on UTC date boundaries."`
  - `prs_opened`, `max_prs`, `tokens_spent`, `max_tokens`, `repos_created`, `max_repos`
  - `active_locks_count`: `int`
  - `state_db_path`: `str`
  - `single_flight_active_run_id`: `str | None`

### `GET /api/audit`
Explicitly separates static implementation audit from live runtime probe results.
- **Response (`AuditResponse`):**
  - `static_summary`: text matching `python -m src.main --audit`
  - `unimplemented_cli_flags`: `["--resume", "--max-runtime", "--verbose"]` with explicit no-op descriptions
  - `live_probes`: `{ env_file_present, github_token_configured, gemini_api_key_configured, discord_webhook_configured, docker_healthy, opted_in_repos_count, auto_merge_tier_2, allow_repo_creation }`

### `GET /api/repos` & `POST /api/repos`
- `GET /api/repos`: returns allowlisted `OPTED_IN_REPOS` in `fair_repository_order`, `paused` flag, live SQLite `repository_locks` record (`locked`, `owner_token`, `acquired_at`, `expires_at`, `remaining_seconds`), `lock_warning` (SQLite non-distributed note), and `latest_run` summary.
- `POST /api/repos`: validates `owner/repo`, adds to `OPTED_IN_REPOS` in `.env` (or runtime store if `.env` absent, creating `.env` only safely when requested or updating runtime override + `.env` safely).

### `POST /api/repos/{owner}/{repo}/pause` & `/unpause`
- Validates `owner/repo` is in `OPTED_IN_REPOS`. Updates `PAUSED_REPOS` in `.env` / runtime settings and clears settings cache.

### `POST /api/repos/{owner}/{repo}/lock/acquire` & `/release`
- Validates `owner/repo` is in `OPTED_IN_REPOS`. Inspects/acquires/releases the row in SQLite `repository_locks` (2h TTL).

### `GET /api/runs`, `GET /api/runs/{run_id}`, `POST /api/runs`, `POST /api/runs/{run_id}/cancel`
- `POST /api/runs` request (`DispatchRunRequest`):
  - `scope`: `"repo" | "all"`
  - `repo`: `str | None` (validated against `OPTED_IN_REPOS` when `scope == "repo"`)
  - `task`: `"auto" | "docs_sync" | "tests_hygiene" | "dependency_update" | "issue_to_code"`
  - `dry_run`: `bool = true`
  - `inspect_only`: `bool = false`
  - `no_notify`: `bool = false`
  - `max_retries`: `int` (`1..10`)
  - `scaffold_ideas`: `bool = false`
  - `propose_extractions`: `bool = false`
- **Fail-Closed Enforcement:**
  - Rejects non-opted-in repos (`403`).
  - Rejects concurrent run if a run is already active (`409`, `MAX_CONCURRENT_REPOSITORIES=1`).
  - If `docker_healthy == False` and `not inspect_only` (normal maintenance / scaffold), fails closed (`400` / pre-flight block) with clear remediation (`--inspect-only --dry-run` or start Docker).
  - Requires `GITHUB_TOKEN` and `GEMINI_API_KEY` for live/graph runs (surfaces clear `400` error when missing).

### `GET /api/runs/{run_id}/stream` (SSE)
Emits `text/event-stream` frames:
- `event: snapshot` — initial run record and node states
- `event: node` — `{ run_id, node_id, outcome, duration, bar_start, bar_width, payload }`
  - Maps LangGraph nodes (`inspect_repo` -> `inspect_repository`, `plan_task` -> `plan_task`, `prepare_branch` -> `prepare_branch`, `generate_changes` -> `generate_changes`, `run_sandbox` -> `verify_sandbox`, `secret_scan` -> `scan_secrets`, `publish_pr` -> `publish_or_stop`, post-run -> `report_run`).
- `event: log` — `{ id, ts, level, mod, msg }` (always passed through `redact_secrets()`)
- `event: done` — `{ run_id, status, run }`

### `GET /api/runs/{run_id}/report?format=json|md`
Returns downloadable JSON or Markdown report generated via `src/notifications/reporting.py` (with secret redaction).

### `GET /api/config`, `PATCH /api/config`, `GET /api/config/env-export`
- `GET /api/config`: returns field metadata grouped by tab (`core`, `sandbox`, `budgets`, `notify`, `danger`), current values (with `GITHUB_TOKEN`, `GEMINI_API_KEY`, `DISCORD_WEBHOOK_URL` always replaced by `[REDACTED]` + `is_configured`), `wiring_status` (`WIRED` | `DECLARED_ONLY`), default, and constraints.
- `PATCH /api/config`: validates updates against Pydantic `Settings`. Rejects setting secrets directly to `[REDACTED]`. Enabling `AUTO_MERGE_TIER_2` or `ALLOW_REPO_CREATION` requires `confirmation_phrase` matching the exact key name.
- `GET /api/config/env-export`: returns `.env` text with `GITHUB_TOKEN=[REDACTED]`, `GEMINI_API_KEY=[REDACTED]`, `DISCORD_WEBHOOK_URL=[REDACTED]`.

### `POST /api/notifications/test`
Calls `DiscordNotifier.send_test_message()` using configured `DISCORD_WEBHOOK_URL`. Returns HTTP `400`/`502` with clear message if unconfigured or delivery fails.

### `GET /api/readiness` & `PATCH /api/readiness`
Reads and persists the 9 P0 readiness checklist items in `data/readiness.json`.

### `GET /api/logs/recent`
Returns up to 200 recent redacted structured log entries from the in-memory ring buffer.

### `GET /api/github/repos` & `GET /api/github/token-info`
Uses `GITHUB_TOKEN` to inspect token scopes/validity (`X-OAuth-Scopes`, rate limit) and list up to 300 repositories from the authenticated GitHub account merged with `OPTED_IN_REPOS`, `PAUSED_REPOS`, and SQLite lock status. Never exposes the raw token.

### `GET /api/workflow`, `PATCH /api/workflow`, `POST /api/workflow/sync-github`, `POST /api/workflow/trigger`
- Reads and updates `.github/workflows/agent_cron.yml` daily UTC `cron` schedule, `permissions` (`contents`, `pull-requests`, `issues`), `timeout-minutes`, `manual_default_dry_run`, and `scheduled_dry_run`.
- `sync-github` syncs non-secret settings to GitHub Actions repository variables via the GitHub REST API; `trigger` dispatches `agent_cron.yml` on GitHub Actions.

---

## 3. Intentional Gaps & Read-Only / Unwired Boundaries

1. **Unimplemented CLI Flags:** `--resume`, `--max-runtime`, and `--verbose` are surfaced explicitly as `UNIMPLEMENTED / NO-OP` in the UI and API metadata.
2. **Declared-Only Settings:** `MAX_GLOBAL_RUNTIME_SECONDS`, `MAX_REPO_RUNTIME_SECONDS`, `MAX_TASKS_EVALUATED_PER_REPO`, `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY`, `MAX_PRS_PER_REPO_PER_DAY`, `MAX_CI_MONITOR_SECONDS`, and `MAX_CONCURRENT_REPOSITORIES` are tagged `DECLARED_ONLY` because `src/main.py` does not enforce them yet.
3. **OSV Lookup Honesty:** When OSV lookup fails or throws, `inspect_repo` / `dependencies.py` surfaces `osv_status: "unknown"` / `"check_failed"` rather than reporting clean/no advisories.
4. **Local-Only SQLite Persistence:** `data/agent_state.db`, `data/runs/`, `data/reports/`, and `data/readiness.json` are local-only; SQLite locking is not a distributed lock service.
5. **No Live GitHub PR Polling / No PostgreSQL:** The left-rail git snapshot inspects the local workspace checkout safely via read-only `git` commands; remote GitHub PR mergeability is not polled continuously unless a run inspects a repo.
