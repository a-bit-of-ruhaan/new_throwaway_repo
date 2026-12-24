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

> [!IMPORTANT]
> **Entry Point Clarification**: The `main.py` file in the project root is an unrelated standalone script. **Always use `python -m src.main` for the CLI and `python -m src.api` for the local control plane backend** to avoid accidental execution of the wrong script.

```text
.
├── src/
│   ├── config.py                # Central Pydantic v2 Settings (env + .env)
│   ├── logging_config.py        # Structured JSON logger, ring buffer & secret redaction
│   ├── main.py                  # Primary CLI 
│   ├── agent/                   # LangGraph state, nodes, and orchestration
│   ├── api/                     # FastAPI Control Plane & SSE Backend
│   ├── github_tools/            # Allowlist policy, Git manager & PyGithub client
│   ├── guards/                  # Branch, secret, and budget guards
│   ├── sandbox/                 # Docker verification & stack detection
│   ├── scaffolder/              # Idea scaffolding & module extraction
│   └── notifications/           # Discord & Markdown reporting
├── frontend/                    # React + Tailwind Control Plane UI
├── docker/                      # Application and Sandbox Dockerfiles
├── tests/                       # Pytest unit and integration tests
├── docs/                        # Detailed architectural and user documentation
├── main.py                      # Unrelated standalone root script
├── pyproject.toml               # PEP 621 metadata and dependencies
└── docker-compose.yml           # Production deployment configuration
```