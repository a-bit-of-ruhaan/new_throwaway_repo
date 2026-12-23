# Architecture

The Autonomous GitHub Repo Maintainer (v0.2.0) is a modular, stateful AI agent designed for safety, resilience, and observability. It utilizes a LangGraph-based workflow to orchestrate maintenance tasks across a fleet of opted-in repositories.

## Core Components

### 1. LangGraph Orchestrator (`src/agent/`)
The heart of the system is a stateful directed acyclic graph (DAG) built with LangGraph. It manages the transition between inspection, planning, implementation, verification, and publication. The state is preserved across nodes, allowing for self-healing loops (e.g., retrying edits if sandbox verification fails).

### 2. Dual-Backend State Store (`src/api/state_store.py`, `src/guards/state_store.py`)
Persistence is handled by a flexible backend architecture:
- **SQLite (WAL mode)**: Default for local or single-node deployments, providing high performance and concurrency support via Write-Ahead Logging.
- **PostgreSQL**: Used for distributed or cloud-native deployments (enabled via `DATABASE_URL`), ensuring shared state across multiple agent instances.
The state store tracks repository locks, daily budgets (PRs, tokens), run history, and persistent reports.

### 3. Resilience & Gemini Failover (`src/agent/llm.py`)
The `GeminiLLMClient` provides a robust interface to Google Gemini 4. It features:
- **Primary + 4 Backups**: Automatic failover across five API keys to mitigate quota exhaustion, rate limits, or transient gateway timeouts (504).
- **Structured Output**: Strict enforcement of Pydantic schemas for maintenance plans and code changes.

### 4. Hardened Docker Sandbox (`src/sandbox/`)
All generated code is verified in an isolated environment:
- **Network-Disabled**: Containers run with `network_mode="none"` to prevent data exfiltration.
- **Read-Only Root**: The filesystem is largely read-only, with specific `tmpfs` mounts for temporary work.
- **Auto-Detection**: `detector.py` automatically identifies the project stack (Python or Node.js) and selects the appropriate verification commands.

### 5. Control Plane (`src/api/` & `frontend/`)
A modern management interface consisting of:
- **FastAPI Backend**: Provides REST endpoints for configuration, run management, and repository discovery. It uses Server-Sent Events (SSE) to stream live execution logs and progress to the UI.
- **React Frontend**: A Tailwind-powered dashboard for monitoring active runs, reviewing diffs, inspecting "Push Gate" results, and managing settings.

## Daily Flow

The system typically follows this sequence during a maintenance cycle:

1. **Discovery & Fair Rotation**: Select repositories from `OPTED_IN_REPOS`, prioritizing those not recently processed.
2. **Lock Acquisition**: Secure a repository-specific lock in the state store to prevent concurrent modifications.
3. **Multi-Stage Inspection**:
    - Collect metadata and recent commit history.
    - Parse dependencies (and check for OSV vulnerabilities).
    - Map the file tree and extract relevant code context.
4. **Task Planning**: The LLM evaluates the context and proposes a focused `MaintenancePlan`.
5. **Implementation**:
    - A dedicated feature branch `ai/<task>-YYYY-MM-DD` is created.
    - The LLM generates a `CodeChangeSet` (up to 8 files).
    - Files are modified using a path-traversal-safe `file_ops` utility.
6. **Verification (Push Gate)**:
    - **Sandbox Run**: Code is executed in the Docker sandbox; failure triggers a retry loop.
    - **Secret Scanning**: Diffs are scanned for credentials, tokens, or private keys.
7. **Classification & Publication**: The change is categorized into risk tiers. Based on the `AUTONOMY_TIER`, the system either opens a Draft PR, a standard PR, or stops at a dry-run local commit.
8. **Reporting**: Outcomes are saved as Markdown/JSON artifacts and optionally broadcast via Discord webhooks.
9. **Cleanup**: Locks are released and workspaces are purged.