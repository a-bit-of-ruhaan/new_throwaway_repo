# Autonomous GitHub Repo Maintainer — Standing Rules

## Project Goal
Build a production-grade, stateful AI agent that inspects opted-in GitHub repositories, makes safe improvements inside a network-disabled Docker sandbox, pushes only to feature branches, opens pull requests under tiered autonomy, and sends notifications via Discord webhook.

## Modular Architecture
All application code lives under `src/` with strict separation of concerns:
- `src/config.py` — Central Pydantic `Settings` runtime configuration.
- `src/guards/` — Safety guards (branch protection, `secret_scanner`, push gates).
- `src/sandbox/` — Network-disabled Docker sandbox execution (Phase 2).
- `src/github_tools/` — GitHub API and pull request tooling (Phase 3).
- `src/agent/` — Stateful LangGraph agent orchestration loop (Phase 4).

## Hard Constraints
1. **No Protected-Branch Pushes**: Automated git pushes to `main` or `master` are strictly disallowed. All changes must go through feature branches formatted as `ai/<task>-YYYY-MM-DD`.
2. **Mandatory Push Gate**: Every git push in later phases MUST be gated by:
   - Docker sandbox verification returning exit code `0`, AND
   - A clean `secret_scanner` pass with zero detected secrets.
3. **Centralized Config**: All runtime configuration must load through Pydantic `Settings` in `src/config.py` (no ad-hoc `os.environ` / `os.getenv` lookups across modules).
4. **Gemini 4 / `langchain-google-genai` 4.x Rules**:
   - For Gemini 4 models (`gemini-4-hydrogen`) via `langchain-google-genai` 4.x, do NOT hardcode `temperature=0.7` — leave `temperature` unset so it defaults to `1.0`.
   - Read model output via `response.text` rather than raw `response.content`.
