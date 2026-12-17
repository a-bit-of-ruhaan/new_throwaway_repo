# Autonomous GitHub Repo Maintainer (v1.0)

A production-grade, stateful AI agent powered by **LangGraph** and **Gemini 4** (`gemini-4-hydrogen`) that inspects opted-in GitHub repositories, runs improvements inside a hardened, network-disabled Docker sandbox, pushes exclusively to `ai/<task>-YYYY-MM-DD` feature branches, opens pull requests under tiered autonomy, scaffolds approved ideas, proposes module extractions, and delivers Discord webhook notifications.

## Architecture (`src/`)

- `src/config.py` — Central Pydantic v2 `Settings` runtime configuration (env + `.env`).
- `src/logging_config.py` — Structured JSON logging with automatic secret/webhook redaction.
- `src/guards/` — Branch protection (`branch_guard.py`), deterministic `secret_scanner.py`, fail-closed `push_gate.py`, and SQLite-backed daily `BudgetGuard` (`budget.py`).
- `src/sandbox/` — Stack/command detector (`detector.py`) and hardened, network-disabled Docker container runner (`runner.py`).
- `src/github_tools/` — Allowlist & tiered autonomy policy (`policy.py`), GitPython workspace manager (`git_ops.py`), and PyGithub REST client (`client.py`).
- `src/agent/` — Dependency/OSV security scanner (`dependencies.py`), repository context inspector (`inspector.py`), safe file editor (`file_ops.py`), Gemini 4 structured output adapter (`llm.py`), LangGraph state/nodes/graph (`state.py`, `nodes.py`, `graph.py`).
- `src/scaffolder/` — Ideas parser (`ideas.py`), `fastapi`/`nextjs`/`python-cli` blueprint generator & gated publisher (`templates.py`), and reusable module extraction detector (`extractor.py`).
- `src/notifications/` — Discord webhook embed client (`discord.py`) and Markdown/JSON run reporting (`reporting.py`).
- `src/main.py` — Unified CLI supporting `--check`, `--test-notify`, `--repo`, `--all`, `--task`, `--dry-run`, `--no-notify`, `--summary-file`, `--scaffold-ideas`, and `--propose-extractions`.

## Safety & Tiered Autonomy

- **No Protected-Branch Pushes**: `main`, `master`, `production`, `prod`, `develop`, `release/*`, and `hotfix/*` are strictly blocked; automated commits/pushes require `ai/<slug>-YYYY-MM-DD`.
- **Mandatory Push Gate**: Every commit/push and PR requires passing Docker sandbox verification (`exit_code == 0`) AND zero findings from `secret_scanner`.
- **Tiered Autonomy**:
  - `TIER_2_AUTO_MERGE`: Small `docs_sync` / `formatting` changes within `tier2_max_diff_lines` (auto-merged only when `auto_merge_tier_2=true` and CI checks pass).
  - `TIER_1_SAFE_PR`: Larger docs/formatting or `tests_hygiene` changes (normal PR, human merges).
  - `TIER_3_HUMAN_APPROVAL`: `dependency_update`, `issue_to_code`, `refactor`, `security_patch`, or any touch to sensitive paths (`.github/workflows/`, `docker/`, `Dockerfile`, `pyproject.toml`, `requirements*`, `package.json`, `.env*`) — **always opened as a Draft PR**.

## Quick Start

1. **Create virtual environment & install dependencies**

   ```bash
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. **Configure environment**

   Copy `.env.example` to `.env` and fill in `GITHUB_TOKEN`, `GEMINI_API_KEY`, `OPTED_IN_REPOS`, and optionally `DISCORD_WEBHOOK_URL`.

3. **Run health & notification checks**

   ```bash
   .\.venv\Scripts\python.exe -m src.main --check
   .\.venv\Scripts\python.exe -m src.main --test-notify
   ```

4. **Build optional custom Python sandbox image**

   ```bash
   docker build -f docker/Dockerfile.python-sandbox -t repo-maintainer-python-sandbox:latest .
   ```

5. **Run maintenance, issue-to-code, scaffolding, or extraction proposals**

   ```bash
   # Safe dry-run on one repo
   .\.venv\Scripts\python.exe -m src.main --repo owner/repo --task auto --dry-run

   # Address an ai-ready issue (always opens a Tier 3 Draft PR)
   .\.venv\Scripts\python.exe -m src.main --repo owner/repo --task issue_to_code

   # Check dependencies + OSV advisories across all opted-in repos
   .\.venv\Scripts\python.exe -m src.main --all --task dependency_update

   # Scaffold approved ideas from IDEAS_REPO & propose reusable module extractions
   .\.venv\Scripts\python.exe -m src.main --all --scaffold-ideas --propose-extractions --dry-run
   ```

## Running Tests

```bash
# Offline unit & bare-repo integration tests (Phases 1-6)
.\.venv\Scripts\pytest.exe -v -m "not docker"

# Live Docker isolation integration tests (requires running Docker daemon)
.\.venv\Scripts\pytest.exe -v -m docker
```

## GitHub Actions Automation (`.github/workflows/`)

- `.github/workflows/ci.yml`: Runs `pytest -v -m "not docker"` on pushes and PRs to `main`.
- `.github/workflows/agent_cron.yml`: Scheduled daily at `03:00 UTC` with `workflow_dispatch` inputs (`repo`, `task`, `dry_run`, `scaffold_ideas`, `propose_extractions`), caching `data/agent_state.db` per UTC day.
- **Repository Secrets**: `GEMINI_API_KEY`, `AGENT_GITHUB_TOKEN`, `DISCORD_WEBHOOK_URL`.
- **Repository Variables**: `OPTED_IN_REPOS`, `GEMINI_MODEL`, `MAX_PRS_PER_DAY`, `MAX_TOKENS_PER_DAY`, `AUTO_MERGE_TIER_2`, `IDEAS_REPO`, `ALLOW_REPO_CREATION`, `MAX_REPOS_PER_DAY`.
