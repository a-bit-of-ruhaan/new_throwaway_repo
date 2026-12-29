# Architecture

The system is organized into centralized configuration, safety guards, sandbox execution, GitHub tools, LangGraph orchestration, scaffolding, and reporting modules.

## Modular Architecture (`src/`)

All application code lives under `src/` with strict separation of concerns:

- **`src/config.py`**: Central Pydantic v2 `Settings` runtime configuration (env + `.env`).
- **`src/logging_config.py`**: Structured JSON logging with automatic secret/webhook redaction.
- **`src/guards/`**: Branch protection, `secret_scanner`, fail-closed `push_gate`, and SQLite-backed daily `BudgetGuard`.
- **`src/sandbox/`**: Stack/command detector and hardened, network-disabled Docker container runner.
- **`src/github_tools/`**: Allowlist & tiered autonomy policy, GitPython workspace manager, and PyGithub REST client.
- **`src/agent/`**: Dependency/OSV security scanner, repo inspector, safe file editor, Gemini 4 structured output adapter, LangGraph state/nodes/graph, and Gemini API failover/retry logic.
- **`src/scaffolder/`**: Ideas parser, blueprint generator, and reusable module extraction detector.
- **`src/notifications/`**: Discord webhook embed client and Markdown/JSON run reporting.
- **`src/api/`**: Control Plane FastAPI backend, managing SSE streams, run state, and repository locks.
- **`src/production_backend.py`**: Production entry point serving the API, static UI, and async scheduler.

## Daily Flow

1. **Discovery**: Discover and fair-rotate all opted-in repositories.
2. **Locking**: Acquire a repository lock (PostgreSQL or SQLite).
3. **Inspection**: Inspect remote metadata, commits, issues, dependencies (OSV), and tests.
4. **Planning**: Plan a bounded, safe task using Gemini 4.
5. **Branching**: Create an `ai/<task>-YYYY-MM-DD` feature branch.
6. **Implementation**: Generate controlled edits with safe path validation.
7. **Verification**: Run a network-disabled Docker verification suite.
8. **Push Gate**: Scan the final diff for secrets and verify sandbox success.
9. **Publication**: Classify risk tier and open a Pull Request (or Draft).
10. **Reporting**: Persist outcomes to state store and notify via Discord.
