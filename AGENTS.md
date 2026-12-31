# Autonomous GitHub Repo Maintainer — Standing Rules

## Project Goal
Build a production-grade, stateful AI agent that inspects opted-in GitHub repositories, makes safe improvements inside a network-disabled Docker sandbox, pushes exclusively to `ai/<task>-YYYY-MM-DD` feature branches, opens pull requests under tiered autonomy, scaffolds approved ideas, proposes module extractions, and delivers Discord webhook notifications.

> [!IMPORTANT]
> **Entry Point Warning**: The `main.py` file in the project root is an unrelated standalone script. **Always use `python -m src.main` for the CLI and `python -m src.api` for the local control plane backend.**

## Modular Architecture (`src/`)
All application code lives under `src/` with strict separation of concerns:
- `src/config.py` — Central Pydantic v2 `Settings` runtime configuration (env + `.env`).
- `src/logging_config.py` — Structured JSON logging with automatic secret/webhook redaction.
- `src/guards/` — Branch protection, `secret_scanner`, fail-closed `push_gate`, and SQLite-backed daily `BudgetGuard`.
- `src/sandbox/` — Stack/command detector and hardened, network-disabled Docker container runner.
- `src/github_tools/` — Allowlist & tiered autonomy policy, GitPython workspace manager, and PyGithub REST client.
- `src/agent/` — Dependency/OSV security scanner, repo inspector, safe file editor, Gemini 4 structured output adapter, LangGraph state/nodes/graph, and resilience/retry logic.
- `src/scaffolder/` — Ideas parser, blueprint generator, and reusable module extraction detector.
- `src/notifications/` — Discord webhook embed client and Markdown/JSON run reporting.
- `src/api/` — Control Plane FastAPI backend, managing SSE streams, run state, and repository locks.
- `src/production_backend.py` — Production entry point serving the API, static UI, and async scheduler.

## Hard Constraints
1. **No Protected-Branch Pushes**: Automated git pushes to `main`, `master`, `production`, `prod`, `develop`, `release/*`, and `hotfix/*` are strictly blocked. All changes must go through feature branches formatted as `ai/<task>-YYYY-MM-DD`.
2. **Mandatory Push Gate**: Every git push/PR requires passing Docker sandbox verification (`exit_code == 0`) AND zero findings from `secret_scanner`.
3. **Centralized Config**: All runtime configuration must load through Pydantic `Settings` in `src/config.py`.
4. **Gemini 4 / `langchain-google-genai` 4.x Rules**:
   - Do NOT hardcode `temperature=0.7` — leave it unset to default to `1.0`.
   - Read model output via `response.text` rather than raw `response.content`.