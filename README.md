# Autonomous GitHub Repo Maintainer

> **Version `0.2.0`** · Stateful AI repository maintenance engine powered by **LangGraph**, **Gemini 4** (`gemini-4-hydrogen`), a **network-disabled Docker sandbox**, **PostgreSQL / SQLite WAL** durable state, and a **FastAPI + React Control Plane**.

Autonomous GitHub Repo Maintainer inspects opted-in GitHub repositories, plans bounded improvements, generates edits, verifies every change inside a hardened offline Docker container, scans diffs for leaked secrets, opens pull requests under deterministic tiered autonomy, scaffolds approved ideas, proposes reusable module extractions, and reports outcomes to Discord and Markdown/JSON artifacts.

---

## Table of Contents

- [Key Features](#key-features)
- [Architecture & Repository Layout](#architecture--repository-layout)
- [Workflow Explanations](#workflow-explanations)
  - [1. Single-Repository LangGraph Maintenance Workflow](#1-single-repository-langgraph-maintenance-workflow)
  - [2. Multi-Repository Daily Batch, Fair Rotation & Resilience Workflow](#2-multi-repository-daily-batch-fair-rotation--resilience-workflow)
  - [3. Tiered Autonomy & Fail-Closed Push Gate Workflow](#3-tiered-autonomy--fail-closed-push-gate-workflow)
  - [4. Issue-to-Code & OSV Dependency Security Workflow](#4-issue-to-code--osv-dependency-security-workflow)
  - [5. Approved Ideas Scaffolder Workflow (`--scaffold-ideas`)](#5-approved-ideas-scaffolder-workflow---scaffold-ideas)
  - [6. Reusable Module Extraction Workflow (`--propose-extractions`)](#6-reusable-module-extraction-workflow---propose-extractions)
  - [7. Control Plane UI & Live SSE Workflow (`--serve`)](#7-control-plane-ui--live-sse-workflow---serve)
- [Quick Start](#quick-start)
- [CLI Reference](#cli-reference)
- [Control Plane UI & REST API](#control-plane-ui--rest-api)
- [Configuration Reference](#configuration-reference)
- [Docker & Production Deployment](#docker--production-deployment)
- [GitHub Actions Automation](#github-actions-automation)
- [Testing](#testing)
- [Additional Documentation](#additional-documentation)

---

## Key Features

### Safety-First Execution & Fail-Closed Guards
- **Strict Repository Allowlist**: Only repositories explicitly listed in `OPTED_IN_REPOS` (and not listed in `PAUSED_REPOS`) can be cloned, locked, modified, pushed, or opened as PRs.
- **Protected-Branch Ban**: Operations targeting `main`, `master`, `production`, `prod`, `develop`, `release/*`, `hotfix/*`, or a repository's default branch are blocked by policy and `branch_guard.py`. All automated commits and pushes require an `ai/<slug>-YYYY-MM-DD` feature branch.
- **Mandatory Fail-Closed Push Gate**: Every commit, push, and PR requires **both** a passing Docker sandbox run (`exit_code == 0`) **and** zero findings from `secret_scanner.py` (blocking tokens, API keys, private keys, database URIs, webhooks, and `.env*` files).
- **Safe File Editing**: `file_ops.py` rejects path traversal, absolute paths, `.git/`, `.github/workflows/`, `.env*`, `*.pem`, `*.key`, and SSH key files before touching disk.
- **Automatic Secret Redaction**: `logging_config.py` masks GitHub tokens, Google/OpenAI/AWS/Stripe/Slack keys, private keys, database URIs, and Discord webhooks across structured JSON logs, in-memory UI ring buffers, API responses, and saved reports.

### Hardened Offline Docker Sandbox
- **Network-Disabled Verification**: `DockerSandboxRunner` executes project checks with `network_mode="none"`, `network_disabled=True`, `cap_drop=["ALL"]`, `no-new-privileges:true`, read-only root filesystem, `tmpfs` `/tmp` (`noexec,nosuid`), non-root user `65534:65534`, and bounded CPU/memory/PID/output/timeout limits.
- **Stack Auto-Detection**: `detector.py` infers Python (`pyproject.toml`, `requirements.txt`, `setup.py`, `pytest.ini` → `pytest -q` and `python -m compileall -q .`) and Node.js (`package.json` → non-placeholder `test`, `lint`, `typecheck`, `build` scripts).
- **Stale Container Cleanup**: `DockerReaper` sweeps orphaned managed containers (`label=repo-maintainer.managed=true`) on startup, timeout, and shutdown.

### Stateful LangGraph Agent & Gemini 4 Integration
- **Structured Output & Key Failover**: `GeminiLLMClient` (`langchain-google-genai >= 4.0`) enforces Pydantic `MaintenancePlan` / `CodeChangeSet` schemas, leaves `temperature` unset (defaulting to `1.0` per Gemini 4 rules), tracks token budgets, and fails over automatically across `GEMINI_API_KEY` + up to 4 backup keys (`GEMINI_API_KEY_BACKUP_1..4`) on quota/rate-limit/auth errors.
- **Self-Healing Retry Loop**: If file edits or Docker verification fail, the graph feeds truncated stdout/stderr back into `generate_changes` up to `AGENT_MAX_RETRIES` attempts, resetting the working tree cleanly between attempts and on exhaustion.

### Production Batch Orchestration, Persistence & Control Plane
- **Dual State Backend**: Uses **PostgreSQL** (`DATABASE_URL` via `psycopg`) for distributed cloud deployments or **SQLite WAL** (`STATE_DB_PATH`, default `data/agent_state.db`) locally.
- **Atomic Locks & Durable Checkpoints**: `ProductionStateStore` enforces atomic `repository_locks` with 60-second lease heartbeats, UTC-day global & per-repo quotas (`PRs`, `tokens`, `tasks evaluated/implemented`, `new repos`), batch run history, and `--resume` checkpoints.
- **Built-In Async UTC Scheduler & GitHub Actions Cron**: Run scheduled daily maintenance inside the container (`SCHEDULER_ENABLED=true`) or via `.github/workflows/agent_cron.yml`.
- **Local Web Control Plane**: FastAPI backend (`src/api/`) + React/Tailwind/Vite UI (`frontend/`) with live SSE run streaming, diff viewer, Push Gate matrix, repository discovery, settings editor, and GitHub Actions workflow sync.

---

## Architecture & Repository Layout

```text
.
├── src/
│   ├── config.py                # Central Pydantic v2 Settings (env + .env)
│   ├── logging_config.py        # Structured JSON logger, ring buffer & secret redaction
│   ├── main.py                  # Primary CLI (--check, --repo, --all, --serve, --scaffold-ideas, etc.)
│   ├── production_backend.py    # Production facade CLI (--serve, --run-daily, --check, --status)
│   ├── guards/
│   │   ├── branch_guard.py      # Protected branch checks & ai/<task>-YYYY-MM-DD validator
│   │   ├── secret_scanner.py    # Deterministic secret & .env file scanner
│   │   ├── push_gate.py         # Fail-closed gate requiring branch + sandbox exit 0 + clean scan
│   │   ├── budget.py            # SQLite daily PR, token, and repo creation BudgetGuard
│   │   ├── repository_lock.py   # Context-managed repository lock with TTL & renewal
│   │   └── state_store.py       # Transactional PostgreSQL / SQLite WAL ProductionStateStore
│   ├── sandbox/
│   │   ├── detector.py          # Static Python / Node ecosystem & verification command detector
│   │   ├── models.py            # SandboxConfig, SandboxRunOptions, SandboxResult, ProjectProfile
│   │   ├── runner.py            # Hardened network-disabled Docker container runner
│   │   └── reaper.py            # Managed Docker container reaper for timeouts/crashes
│   ├── github_tools/
│   │   ├── policy.py            # Allowlist, protected branches, sensitive paths & Tier 1/2/3 resolver
│   │   ├── git_ops.py           # GitPython clone/refresh, ai/ branch creation, commit & gated push
│   │   ├── client.py            # PyGithub REST client, PR dedup, Draft PRs, CI-gated Tier 2 merge
│   │   └── preflight.py         # Repository access & permission preflight checks
│   ├── agent/
│   │   ├── state.py             # Typed LangGraph AgentState definition
│   │   ├── schemas.py           # MaintenancePlan, CodeChangeSet, FileEdit, AgentRunSummary
│   │   ├── dependencies.py      # Manifest parsers (PEP 508, pyproject.toml, package.json) & OSV lookup
│   │   ├── inspector.py         # Bounded, priority-sorted repository context collector
│   │   ├── file_ops.py          # Safe path-validated file editor & git working-tree reset
│   │   ├── llm.py               # Gemini 4 structured output adapter with 5-key failover
│   │   ├── nodes.py             # LangGraph node implementations & AgentDependencies
│   │   ├── graph.py             # Compiled StateGraph & streaming runner
│   │   ├── scheduler.py         # Deterministic UTC-day fair repository rotation
│   │   ├── resilience.py        # Retry backoff, WorkspaceHealer & InfrastructureCircuitBreaker
│   │   └── orchestrator.py      # ProductionBatchOrchestrator & DailySchedulerLoop
│   ├── scaffolder/
│   │   ├── ideas.py             # Approved issue & ideas.md parser
│   │   ├── templates.py         # fastapi / nextjs / python-cli blueprints & gated scaffolder
│   │   └── extractor.py         # Reusable module detector & deduplicated proposal issue builder
│   ├── notifications/
│   │   ├── discord.py           # Color-coded Discord webhook embeds with 429 retry & URL redaction
│   │   └── reporting.py         # Markdown step summary & redacted JSON report exporters
│   └── api/
│       ├── app.py               # FastAPI Control Plane server, auth middleware, SPA static hosting
│       ├── run_manager.py       # Single-flight worker & SSE event stream publisher
│       ├── state_store.py       # ControlPlaneStore (.env updates, runs, reports, readiness, git snapshot)
│       ├── config_meta.py       # Field metadata, tab grouping, secret masking & Danger Zone keys
│       ├── github_ops.py        # GitHub token probe, account repo discovery, Actions variable/dispatch sync
│       └── workflow_ops.py      # Safe reader/updater for .github/workflows/agent_cron.yml
├── frontend/                    # React 18 + Vite + Tailwind CSS Control Plane UI
├── docker/
│   ├── Dockerfile.app           # Multi-stage Node + Python production container
│   └── Dockerfile.python-sandbox# Optional pre-warmed Python sandbox image (pytest, ruff, mypy)
├── docker-compose.yml           # PostgreSQL 16 + Maintainer backend/UI stack
├── .github/workflows/
│   ├── ci.yml                   # Offline unit test suite + production frontend build
│   └── agent_cron.yml           # Scheduled daily 03:00 UTC maintenance & workflow_dispatch
├── tests/                       # Pytest suite mirroring src/ modules
└── docs/                        # Detailed architecture, API, config, security & operations guides
```

---

## Workflow Explanations

### 1. Single-Repository LangGraph Maintenance Workflow

Executed by `run_repo_maintenance` / `stream_repo_maintenance` in `src/agent/graph.py` when running `--repo OWNER/REPO` or per repository inside `--all` / Control Plane runs:

```mermaid
flowchart TD
    START([Start]) --> inspect_repo["inspect_repo: metadata, git refresh, stack detect, OSV scan, context"]
    inspect_repo -->|inspect_only or non-ready/error| END_NODE([End])
    inspect_repo -->|ready| plan_task["plan_task: Gemini MaintenancePlan"]
    plan_task -->|should_act=false or no_action| END_NODE
    plan_task -->|should_act=true| prepare_branch["prepare_branch: checkout ai/slug-YYYY-MM-DD"]
    prepare_branch --> generate_changes["generate_changes: Gemini CodeChangeSet + apply_file_edits"]
    generate_changes -->|budget_exceeded| END_NODE
    generate_changes -->|edit_error & retries left| generate_changes
    generate_changes -->|error or retries exhausted| handle_failure["handle_failure: reset_working_tree"]
    generate_changes -->|edited| run_sandbox["run_sandbox: network-disabled Docker suite"]
    run_sandbox -->|failed & retries left| generate_changes
    run_sandbox -->|failed & retries exhausted| handle_failure
    run_sandbox -->|sandbox_passed| secret_scan["secret_scan: scan changed files"]
    secret_scan -->|findings detected| handle_failure
    secret_scan -->|clean| publish_pr["publish_pr: classify tier, dry-run or commit/push/PR"]
    publish_pr --> END_NODE
    handle_failure --> END_NODE
```

1. **`inspect_repo`** (`src/agent/nodes.py`): Fetches repository metadata, recent commits, and up to `MAX_TASKS_EVALUATED_PER_REPO` open `ai-ready` issues; clones or cleanly resets the local workspace (`git clean -fd` + `git reset --hard`); detects the ecosystem (`python` or `node`, stopping with `no_action` for `unknown`); scans manifests via OSV; and builds a bounded context prompt (`<= 35` files, `<= 45,000` chars). If `--inspect-only` is set, the graph stops here without calling Gemini or editing files.
2. **`plan_task`**: Checks task preconditions (e.g., `issue_to_code` requires an `ai-ready` issue; `dependency_update` requires manifests/advisories) and asks Gemini for a `MaintenancePlan` (`docs_sync`, `tests_hygiene`, `dependency_update`, or `issue_to_code`, or `should_act=false`).
3. **`prepare_branch`**: Creates a unique `ai/<task_slug>-YYYY-MM-DD` branch from the repository's default branch.
4. **`generate_changes` ⇄ `run_sandbox` (Self-Healing Loop)**:
   - Verifies PR budget (for live runs), resets dirty worktrees on retry attempts, asks Gemini for a `CodeChangeSet`, and applies validated edits via `apply_file_edits`.
   - Runs detected verification commands in an isolated `network_mode="none"` Docker container (`read_only_workspace=True`).
   - On failure, feeds the failing command output back to `generate_changes` up to `AGENT_MAX_RETRIES` times.
5. **`secret_scan`**: Scans every modified and untracked file via `secret_scanner.scan_files`. If any finding is detected, resets the working tree immediately and routes to `handle_failure` (`blocked_secret`).
6. **`publish_pr`**: Classifies the diff via `resolve_autonomy_tier`. Under `--dry-run`, logs the would-be tier and branch without committing, pushing, or opening PRs. Otherwise commits, passes the mandatory push gate, pushes `ai/<task>-YYYY-MM-DD`, opens (or deduplicates) the PR, comments on the linked issue if applicable, and attempts Tier 2 auto-merge only if explicitly enabled and CI checks pass.

---

### 2. Multi-Repository Daily Batch, Fair Rotation & Resilience Workflow

Executed by `ProductionBatchOrchestrator` (`src/agent/orchestrator.py`) when running `python -m src.main --all`, `python -m src.production_backend --run-daily`, the built-in `DailySchedulerLoop`, or `.github/workflows/agent_cron.yml`:

```mermaid
flowchart LR
    A[Reap stale Docker containers & verify daemon] --> B[Filter PAUSED_REPOS & UTC-day --resume checkpoints]
    B --> C[Rotate order via fair_repository_order]
    C --> D[Check global runtime budget & circuit breaker]
    D --> E[Check global + per-repo quotas]
    E --> F[GitHub permissions preflight]
    F --> G[Acquire atomic DB lock + 60s heartbeat]
    G --> H[WorkspaceHealer + LangGraph run with per-repo timeout]
    H --> I[Record usage, save checkpoint, release lock]
    I --> J[Write batch JSON report & send Discord digest]
```

- **Fair Daily Rotation**: `fair_repository_order` rotates `OPTED_IN_REPOS` deterministically by UTC day index so later repositories are not starved when daily PR or token budgets run out.
- **Durable `--resume` Checkpoints**: Repositories already recorded today (UTC) with terminal statuses (`pr_opened`, `dry_run_passed`, `no_action`, `skipped_paused`) in `repo_checkpoints` are skipped unless `--no-resume` is passed.
- **Distributed-Safe Locking**: `ProductionStateStore.acquire_lock` atomically claims `repository_locks` (`LOCK_TTL_SECONDS`) and renews leases every 60 seconds via a background heartbeat thread.
- **Workspace & Container Resilience**: `WorkspaceHealer` removes stale `.git/index.lock` files or corrupt clones before execution; `DockerReaper` kills/removes timed-out containers via `run-id` labels.
- **Fault Isolation & Circuit Breaker**: Exceptions or timeouts in one repository are isolated, checkpointed, and never crash the batch. Three consecutive infrastructure errors trip `InfrastructureCircuitBreaker` to halt the batch cleanly.
- **Bounded Execution**: Enforces `MAX_GLOBAL_RUNTIME_SECONDS`, `MAX_REPO_RUNTIME_SECONDS`, `MAX_CONCURRENT_REPOSITORIES` (`1..10`), `MAX_PRS_PER_DAY`, `MAX_TOKENS_PER_DAY`, `MAX_PRS_PER_REPO_PER_DAY`, `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY`, and `MAX_TASKS_EVALUATED_PER_REPO`.

---

### 3. Tiered Autonomy & Fail-Closed Push Gate Workflow

Every automated change passes two deterministic enforcement layers (`src/github_tools/policy.py`, `src/guards/push_gate.py`, `src/github_tools/git_ops.py`):

| Tier | Trigger Conditions | PR Behavior |
| --- | --- | --- |
| **Tier 2 (`auto_merge_safe`)** | `docs_sync` or `formatting` only, non-empty diff `<= TIER2_MAX_DIFF_LINES` (default `120`), no sensitive/executable files | Normal PR; auto-merged **only** when `AUTO_MERGE_TIER_2=true`, `AUTONOMY_TIER=auto_merge_safe`, and GitHub CI status/check-runs pass within `MAX_CI_MONITOR_SECONDS` |
| **Tier 1 (`pr_review_required`)** | Larger `docs_sync`/`formatting`, or `tests_hygiene` up to `3 * TIER2_MAX_DIFF_LINES`, with no sensitive paths | Normal PR requiring human review and merge |
| **Tier 3 (`human_approval_required`)** | `dependency_update`, `issue_to_code`, `refactor`, `security_patch`, `bug_fix`, `module_extraction`, `tests_hygiene > 3 * TIER2_MAX_DIFF_LINES`, or **any** edit touching `.github/workflows/`, `docker/`, `Dockerfile*`, `pyproject.toml`, `requirements*`, `package.json`, `package-lock.json`, `.env*` | **Always opened as a Draft PR** (`draft=True`); never auto-merged |

**Fail-Closed Push Gate Checklist**:
1. Target repository must match `OPTED_IN_REPOS`.
2. Branch name must start with `ai/` (`ai/<slug>-YYYY-MM-DD`) and never match `main`, `master`, `production`, `prod`, `develop`, `release/*`, `hotfix/*`, or the repo's default branch.
3. Active git HEAD must match the target `ai/` branch with a non-empty diff.
4. `sandbox_results` must be non-empty with every command returning `exit_code == 0` and `timed_out == False`.
5. `secret_scanner` must return `0` findings across all changed/untracked files.

---

### 4. Issue-to-Code & OSV Dependency Security Workflow

- **Issue-to-Code (`--task issue_to_code` or `auto`)**: Discovers open issues labeled `AI_READY_LABEL` (default `ai-ready`), enforces that the planned `issue_number` matches an actual open `ai-ready` issue, embeds `Closes #<issue_number>` in the PR body, always opens a **Tier 3 Draft PR**, and posts a summary comment back onto the issue.
- **OSV Dependency Check (`--task dependency_update` or `ENABLE_OSV_CHECK=true`)**:
  - `scan_repo_dependencies` parses `requirements*.txt`, `pyproject.toml` (`[project].dependencies`), and `package.json` (`dependencies` + `devDependencies`).
  - Queries `https://api.osv.dev/v1/querybatch` for pinned package versions.
  - Preserves explicit advisory status (`clean`, `vulnerable`, `unknown`, `check_failed`, `disabled`, `not_applicable`) so network or HTTP errors never masquerade as "0 vulnerabilities". Dependency updates always route to **Tier 3 Draft PRs**.

---

### 5. Approved Ideas Scaffolder Workflow (`--scaffold-ideas`)

Implemented in `src/scaffolder/ideas.py` and `src/scaffolder/templates.py`:

1. **Discovery**: Fetches issues labeled `IDEAS_APPROVED_LABEL` (default `scaffold-approved`, excluding `scaffolded`) and parses unchecked `- [ ] [approved] <name> (<stack>): <description>` lines from `ideas.md` inside `IDEAS_REPO`.
2. **Blueprint Generation**: Renders starter files for `fastapi`, `nextjs`, or `python-cli` (including `README.md`, `.gitignore`, `Dockerfile`, app code, and tests).
3. **Optional LLM Tailoring & Safety Gates**: Tailors starter files via Gemini if detailed requirements are present, runs `secret_scanner`, and verifies the scaffold inside the network-disabled Docker sandbox.
4. **Safe Publication**:
   - Under `--dry-run`, stops with `dry_run_passed` without creating any GitHub repository.
   - Live creation requires `ALLOW_REPO_CREATION=true` and available `MAX_REPOS_PER_DAY` quota.
   - Creates the repository via GitHub API (`private=NEW_REPOS_PRIVATE_BY_DEFAULT`, `auto_init=True`), commits and pushes **only** to an `ai/scaffold-<repo>-YYYY-MM-DD` branch, opens a **Draft PR**, and labels/comments on the originating ideas issue as `scaffolded`.

---

### 6. Reusable Module Extraction Workflow (`--propose-extractions`)

Implemented in `src/scaffolder/extractor.py`:

1. Scans top-level and `src/` subdirectories (excluding tests, build/cache dirs, docs, and dotfiles) for folders with `>= 3` code files (`.py`, `.ts`, `.tsx`, `.js`, `.jsx`), `>= 120` lines, and either a reusable name (`utils`, `common`, `shared`, `sdk`, `client`, `api_client`, `components`, `ui`, `lib`, `core`) or a package entrypoint (`__init__.py`, `index.ts`, `index.tsx`, `index.js`).
2. Sends top candidates to Gemini (`ExtractionProposalSchema`) to assess reuse value, public interface, and migration steps.
3. Under `--dry-run`, reports the candidate locally; otherwise opens a deduplicated GitHub issue labeled `extraction-proposal` (never modifying code directly).

---

### 7. Control Plane UI & Live SSE Workflow (`--serve`)

Served by FastAPI (`src/api/app.py`) + React (`frontend/`):

- **Run Agent (`WorkspaceView`)**: Choose scope (`All Repositories` or a single allowlisted repo), task category, `Dry-Run` / `Inspect-Only` / `No-Notify` / `Scaffold Ideas` / `Propose Extractions` / `Max Retries` toggles, preview the equivalent CLI command, dispatch runs, and watch an 8-stage live execution waterfall over SSE (`GET /api/runs/{id}/stream`) with cooperative cancellation.
- **Changes & History (`ChangesView`)**: Inspect past runs, context inventory (files/chars), OSV security status, Push Gate pass/fail matrix, unified file diff previews, and download JSON/Markdown reports.
- **Usage & Budgets (`UsageView`)**: Track UTC-day PRs, tokens, new-repo quotas, recent batch runs, and per-repo daily consumption.
- **Repositories (`ReposView`)**: Inspect authenticated GitHub account repositories (`GET /api/github/repos`), toggle allowlist opt-in, pause/unpause repos, and acquire/release atomic repository locks.
- **Safety & Settings (`SettingsView`)**: Manage write-only redacted secrets (`GITHUB_TOKEN`, primary + 4 backup Gemini keys, `DISCORD_WEBHOOK_URL`, `DATABASE_URL`), edit runtime configuration, toggle Danger Zone flags (`AUTO_MERGE_TIER_2`, `ALLOW_REPO_CREATION` requiring exact typed confirmation), test Discord alerts, edit `.github/workflows/agent_cron.yml` schedules, sync GitHub Actions variables, and view the live redacted console drawer.

---

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (tested on Python 3.11–3.15)
- **Docker Desktop / Docker Engine** (required for live sandbox verification; `--inspect-only` and offline unit tests work without Docker)
- **Node.js 22+** (only needed to develop or rebuild `frontend/`)
- A **GitHub Personal Access Token** (`GITHUB_TOKEN`) and **Gemini API Key** (`GEMINI_API_KEY`)

### 2. Install Backend Dependencies & Configure `.env`

```powershell
# Windows PowerShell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Copy-Item .env.example .env
# Edit .env to set GITHUB_TOKEN, GEMINI_API_KEY, OPTED_IN_REPOS, etc.
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
```

### 3. Verify Health & Optional Sandbox Image

```bash
# Validate config, budgets, and Docker daemon connectivity
python -m src.main --check

# Check current UTC-day usage and active locks
python -m src.main --status

# Send a test Discord webhook embed (requires DISCORD_WEBHOOK_URL)
python -m src.main --test-notify

# Optional: build pre-warmed Python sandbox image (includes pytest, ruff, mypy)
docker build -f docker/Dockerfile.python-sandbox -t repo-maintainer-python-sandbox:latest .
```

### 4. Run the Control Plane UI (Recommended for Local Management)

```powershell
# Install and build the React UI (use npm.cmd on Windows if npm.ps1 is restricted)
Push-Location frontend
npm.cmd install
npm.cmd run build
Pop-Location

# Start FastAPI Control Plane (serves both /api/* and built frontend/dist at http://127.0.0.1:8000)
.\.venv\Scripts\python.exe -m src.main --serve
```

For frontend hot-reload during UI development, run `npm.cmd run dev` inside `frontend/` (`http://127.0.0.1:5173` proxies `/api` to `http://127.0.0.1:8000`).

---

## CLI Reference

### Primary CLI (`python -m src.main`)

```bash
# Diagnostics & Control Plane
python -m src.main --check
python -m src.main --status
python -m src.main --audit
python -m src.main --test-notify
python -m src.main --serve --host 127.0.0.1 --port 8000

# Single repository (safe dry-run)
python -m src.main --repo owner/repo --task auto --dry-run

# Single repository (live PR creation for an ai-ready issue)
python -m src.main --repo owner/repo --task issue_to_code

# Read-only inspection across all opted-in repos (no edits, no LLM, works without Docker)
python -m src.main --all --inspect-only --dry-run

# Full daily batch across OPTED_IN_REPOS with durable checkpoints & JSON/Markdown reports
python -m src.main --all --resume --task auto --report data/reports/daily.json --summary-file data/reports/daily.md

# Ideas scaffolding & reusable module extraction proposals
python -m src.main --all --scaffold-ideas --propose-extractions --dry-run
```

| Flag | Description |
| --- | --- |
| `--check` | Validate configuration, budgets, and Docker daemon health |
| `--status` | Print current UTC-day PR/token/repo usage, backend type, and active locks |
| `--audit` | Print implementation and safety boundary audit summary |
| `--test-notify` | Send a test Discord webhook notification |
| `--repo OWNER/REPO` | Target a single repository in `OPTED_IN_REPOS` |
| `--all` | Run the crash-proof batch orchestrator across all `OPTED_IN_REPOS` |
| `--task` | `auto` (default), `docs_sync`, `tests_hygiene`, `dependency_update`, `issue_to_code` |
| `--dry-run` | Run inspect → plan → code → sandbox → secret scan without committing/pushing/PRs |
| `--inspect-only` | Inspect repositories only; skip LLM planning/editing and writes |
| `--resume` / `--no-resume` | Skip repos already completed today (UTC) via `repo_checkpoints` (default: `--resume`) |
| `--scaffold-ideas` | Parse `IDEAS_REPO` issues & `ideas.md` and scaffold approved ideas |
| `--propose-extractions` | Detect standalone reusable folders and open `extraction-proposal` issues |
| `--no-notify` | Suppress Discord webhook notifications |
| `--max-runtime SECONDS` | Override `MAX_GLOBAL_RUNTIME_SECONDS` |
| `--max-retries N` | Override `AGENT_MAX_RETRIES` |
| `--report PATH` | Write redacted JSON report |
| `--summary-file PATH` | Write Markdown summary file (also writes `$GITHUB_STEP_SUMMARY` when set) |
| `--verbose` | Enable `DEBUG` structured JSON logging |
| `--serve`, `--host`, `--port`, `--allow-unauthenticated` | Run the FastAPI Control Plane server (refuses non-localhost bind without `CONTROL_PLANE_TOKEN` unless `--allow-unauthenticated` is passed) |

### Production Engine CLI (`python -m src.production_backend`)

Used as the Docker container entrypoint (`CMD ["python", "-m", "src.production_backend", "--serve", "--host", "0.0.0.0", "--port", "8000"]`):

```bash
python -m src.production_backend --check
python -m src.production_backend --status
python -m src.production_backend --run-daily --dry-run
python -m src.production_backend --serve --host 127.0.0.1 --port 8000
```

---

## Control Plane UI & REST API

All `/api/*` responses set `Cache-Control: no-store` and security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`). When `CONTROL_PLANE_TOKEN` is configured, protected endpoints require the `X-Control-Token` header.

| Group | Endpoints |
| --- | --- |
| **Health & Probes** | `GET /api/health/live`, `GET /api/health/ready`, `GET /api/health`, `GET /api/status`, `GET /api/audit`, `GET /api/logs/recent` |
| **Runs & Streaming** | `GET /api/runs`, `POST /api/runs`, `GET /api/runs/{run_id}`, `POST /api/runs/{run_id}/cancel`, `GET /api/runs/{run_id}/stream` (SSE), `GET /api/runs/{run_id}/report?format=json\|md` |
| **Batches & Locks** | `GET /api/batches`, `POST /api/runs/trigger`, `GET /api/locks`, `POST /api/locks/{owner}/{repo}/acquire`, `POST /api/locks/{owner}/{repo}/release` |
| **Repositories** | `GET /api/repos`, `POST /api/repos`, `POST /api/repos/{owner}/{repo}/pause`, `POST /api/repos/{owner}/{repo}/unpause`, `GET /api/github/token-info`, `GET /api/github/repos` |
| **Config & Readiness** | `GET /api/config`, `PATCH /api/config`, `GET /api/config/env-export`, `GET /api/readiness`, `PATCH /api/readiness`, `POST /api/notifications/test` |
| **GitHub Actions Sync** | `GET /api/workflow`, `PATCH /api/workflow`, `POST /api/workflow/sync-github`, `POST /api/workflow/trigger` |

Interactive OpenAPI docs are available at `http://127.0.0.1:8000/api/docs` when `--serve` is running.

---

## Configuration Reference

All settings are validated through Pydantic v2 `Settings` in [`src/config.py`](src/config.py) (see [`.env.example`](.env.example)):

| Category | Variable | Default | Notes |
| --- | --- | --- | --- |
| **Core** | `APP_ENV`, `LOG_LEVEL` | `development`, `INFO` | Runtime mode and structured log level |
| **GitHub** | `GITHUB_TOKEN`, `OPTED_IN_REPOS`, `PAUSED_REPOS`, `AI_READY_LABEL` | `[]`, `[]`, `ai-ready` | Allowlist (`JSON` array or CSV) and pause list |
| **Gemini 4** | `GEMINI_API_KEY`, `GEMINI_API_KEY_BACKUP_1..4`, `GEMINI_MODEL` | `gemini-4-hydrogen` | Automatic failover across up to 5 keys; `temperature` unset |
| **Autonomy** | `AUTONOMY_TIER`, `TIER2_MAX_DIFF_LINES`, `AUTO_MERGE_TIER_2` | `pr_review_required`, `120`, `false` | Tier 2 auto-merge disabled by default |
| **Sandbox** | `SANDBOX_PYTHON_IMAGE`, `SANDBOX_NODE_IMAGE`, `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_MEM_LIMIT`, `SANDBOX_CPUS`, `SANDBOX_PIDS_LIMIT` | `python:3.12-slim`, `node:22-slim`, `120`, `512m`, `1.0`, `128` | Hardened offline container resource bounds |
| **Quotas & Runtime** | `MAX_PRS_PER_DAY`, `MAX_TOKENS_PER_DAY`, `MAX_PRS_PER_REPO_PER_DAY`, `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY`, `MAX_TASKS_EVALUATED_PER_REPO`, `MAX_GLOBAL_RUNTIME_SECONDS`, `MAX_REPO_RUNTIME_SECONDS`, `MAX_CONCURRENT_REPOSITORIES`, `LOCK_TTL_SECONDS`, `MAX_CI_MONITOR_SECONDS` | `3`, `150000`, `2`, `3`, `10`, `1800`, `600`, `1`, `900`, `900` | Daily UTC quotas, timeouts, and lock TTL |
| **State & Security** | `DATABASE_URL`, `STATE_DB_PATH`, `REPORTS_DIR`, `WORKSPACE_DIR`, `CONTROL_PLANE_TOKEN`, `CORS_ALLOWED_ORIGINS` | `data/agent_state.db`, `data/reports`, `.workspaces` | PostgreSQL DSN or local SQLite WAL; Control Plane auth |
| **Scaffolder & OSV** | `IDEAS_REPO`, `IDEAS_APPROVED_LABEL`, `ALLOW_REPO_CREATION`, `NEW_REPOS_PRIVATE_BY_DEFAULT`, `MAX_REPOS_PER_DAY`, `ENABLE_OSV_CHECK` | `scaffold-approved`, `false`, `true`, `1`, `true` | Scaffolder gates and OSV lookup toggle |
| **Scheduler & Discord** | `SCHEDULER_ENABLED`, `SCHEDULER_UTC_HOUR`, `SCHEDULER_UTC_MINUTE`, `SCHEDULED_DRY_RUN`, `DISCORD_WEBHOOK_URL`, `NOTIFY_ON_NO_ACTION`, `NOTIFICATION_TIMEOUT_SECONDS` | `false`, `3`, `17`, `false`, `false`, `10.0` | Built-in UTC cron loop and Discord embed alerts |

---

## Docker & Production Deployment

Run the full production stack (PostgreSQL 16 + FastAPI Control Plane + built React UI + built-in UTC scheduler) via [`docker-compose.yml`](docker-compose.yml):

```bash
cp .env.example .env
# Fill in GITHUB_TOKEN, GEMINI_API_KEY, OPTED_IN_REPOS, CONTROL_PLANE_TOKEN, POSTGRES_PASSWORD

docker compose up -d --build
```

- Exposes the Control Plane at `http://127.0.0.1:8000` (localhost-bound).
- Persists PostgreSQL data (`pg_data`), SQLite/reports (`app_data`), and git workspaces (`app_workspaces`).
- Mounts `/var/run/docker.sock` so the container can spawn isolated sibling verification sandboxes.

---

## GitHub Actions Automation

- **[`.github/workflows/ci.yml`](.github/workflows/ci.yml)**: Runs `pytest -v -m "not docker"` (Python 3.12) and `npm ci && npm run build` (Node 22) on pushes and PRs to `main`.
- **[`.github/workflows/agent_cron.yml`](.github/workflows/agent_cron.yml)**:
  - Runs automatically on a daily schedule (`0 3 * * *` UTC) and manually via `workflow_dispatch` (`repo`, `task`, `dry_run`, `scaffold_ideas`, `propose_extractions`, `inspect_only`).
  - Builds `repo-maintainer-python-sandbox:latest`, restores `data/agent_state.db` cache across runs, validates `GEMINI_API_KEY` + `OPTED_IN_REPOS`, and executes `python -m src.main`.
  - **Required GitHub Secrets**: `GEMINI_API_KEY` (and optional `GEMINI_API_KEY_BACKUP_1..4`), `AGENT_GITHUB_TOKEN` (PAT with `contents`, `pull-requests`, `issues` for cross-repo writes), `DISCORD_WEBHOOK_URL`, `DATABASE_URL` (optional).
  - **Required GitHub Variables**: `OPTED_IN_REPOS` (and optional overrides such as `PAUSED_REPOS`, `GEMINI_MODEL`, `AUTONOMY_TIER`, `MAX_PRS_PER_DAY`, `MAX_TOKENS_PER_DAY`, `SCHEDULED_DRY_RUN`, `IDEAS_REPO`, `ALLOW_REPO_CREATION`).

---

## Testing

```bash
# Offline unit & bare-repo integration tests (no live GitHub/Gemini/Docker required)
pytest -v -m "not docker"

# Live Docker sandbox isolation tests (requires running Docker daemon)
pytest -v -m docker

# Frontend production build verification
cd frontend && npm.cmd run build
```

*(On Windows, if running bare-repo git tests in restricted sandboxes that block MSYS2 `sh.exe`, run `pytest` from a standard local shell or CI runner.)*

---

## Additional Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Daily flow and system modules
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) — Configuration overview
- [docs/CONTROL_PLANE_API.md](docs/CONTROL_PLANE_API.md) — Control Plane API and UI contract
- [docs/DAILY_AUTOMATION.md](docs/DAILY_AUTOMATION.md) — Daily batch automation notes
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — Operational runbooks
- [docs/SECURITY.md](docs/SECURITY.md) — Security boundaries and fail-closed guarantees
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — Common setup and runtime troubleshooting
- [docs/UPGRADE_ROADMAP.md](docs/UPGRADE_ROADMAP.md) — Upgrade roadmap and status
- [docs/PROJECT_AUDIT.md](docs/PROJECT_AUDIT.md) — Baseline project audit notes
