# Autonomous GitHub Repo Maintainer

An AI-assisted repository maintenance agent that inspects explicitly opted-in
GitHub repositories and prepares safe, focused improvements through verified
Pull Requests.

The agent uses LangGraph for a typed stateful workflow, Gemini for bounded
planning and editing, Docker for isolated verification, SQLite for durable
budgets and locks, and GitHub Actions for scheduled execution.

## What It Does

- Inspects every repository in `OPTED_IN_REPOS`
- Reviews source code, tests, documentation, dependencies, commits, issues,
  and pull-request context
- Finds meaningful small, medium, and major improvement opportunities
- Creates isolated `ai/<task>-YYYY-MM-DD` feature branches
- Runs network-disabled Docker verification
- Blocks secrets, protected branches, and out-of-scope file changes
- Opens normal PRs or Draft PRs according to final diff risk
- Continues after isolated repository failures
- Produces Markdown and JSON reports
- Optionally sends Discord summaries

The maintainer does not force commits into a repository. If no worthwhile,
safe improvement is found, it reports `NO_ACTION`.

## Safety and Autonomy

| Tier | Work | Publication behavior |
|---|---|---|
| Tier 2 | Restricted low-risk documentation or formatting | Auto-merge only if explicitly enabled and every gate passes |
| Tier 1 | Larger documentation, tests, and approved fixes | Normal human-reviewed PR |
| Tier 3 | Security, dependencies, refactors, architecture, workflows, APIs, and other sensitive work | Draft PR requiring human approval |

Production defaults:

- Tier 2 auto-merge: disabled
- Repository creation: disabled
- Protected branches: blocked
- Secret findings: blocked
- Final diff, not the initial task label, determines tier
- AI output is advisory and cannot bypass policy

## Architecture

```text
src/
  config.py             Pydantic runtime settings
  logging_config.py     Structured logging and secret redaction
  guards/               Branch, secret, push, budget, and lock guards
  sandbox/              Docker sandbox detection and execution
  github_tools/         Git, GitHub API, PR, and policy operations
  agent/                LangGraph state, nodes, graph, LLM, and inspection
  scaffolder/           Approved idea and module-extraction features
  notifications/        Discord and reporting utilities
tests/                  Unit and integration tests
docs/                   Operational and engineering documentation
.github/workflows/      CI and scheduled maintenance automation
```

## Daily Automation

The scheduled workflow runs at `03:00 UTC` and can also be started manually
from GitHub Actions.

The workflow:

1. Discovers every allowlisted repository.
2. Processes repositories in a fair, deterministic order.
3. Acquires a repository-level lock.
4. Inspects repository state and recent history.
5. Builds and prioritizes candidate tasks.
6. Implements a bounded change when it is safe.
7. Runs the verification suite.
8. Opens or updates the appropriate PR.
9. Produces an aggregate report.

Inspection is independent of the PR budget. If publication or implementation
budget is exhausted, repositories are still inspected and the work is reported
as deferred.

## GitHub Actions Configuration

Required repository secret:

- `GEMINI_API_KEY`

GitHub Actions provides `GITHUB_TOKEN` automatically. The workflow uses
`contents: write`, `pull-requests: write`, and `issues: write` for its limited
GitHub operations.

Repository variables:

- `OPTED_IN_REPOS`
- `GEMINI_MODEL`
- `MAX_PRS_PER_DAY`
- `MAX_TOKENS_PER_DAY`
- `AUTO_MERGE_TIER_2`
- `ALLOW_REPO_CREATION`
- `MAX_REPOS_PER_DAY`
- `PAUSED_REPOS`, optionally

The current allowlist is:

```text
a-bit-of-ruhaan/new_throwaway_repo
```

## Local Setup

Requirements:

- Python 3.11 or newer
- Docker for sandbox verification
- GitHub and Gemini credentials for live maintenance

Create an environment and install dependencies:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill in `.env`, then validate configuration:

```powershell
.\.venv\Scripts\python.exe -m src.main --check
.\.venv\Scripts\python.exe -m src.main --status
```

Run a safe dry run:

```powershell
.\.venv\Scripts\python.exe -m src.main --repo owner/repo --task auto --dry-run --no-notify
```

Inspect every opted-in repository without implementation or publication:

```powershell
.\.venv\Scripts\python.exe -m src.main --all --task auto --dry-run --inspect-only
```

Export a JSON report:

```powershell
.\.venv\Scripts\python.exe -m src.main --all --task auto --dry-run --report daily-report.json
```

## CLI

Existing and upgraded options include:

```text
--check
--test-notify
--repo OWNER/REPO
--all
--task auto|docs_sync|tests_hygiene|dependency_update|issue_to_code
--dry-run
--no-notify
--summary-file PATH
--scaffold-ideas
--propose-extractions
--audit
--resume
--status
--report PATH
--verbose
--max-runtime SECONDS
--max-retries COUNT
--inspect-only
```

## Testing

Offline unit and integration tests:

```powershell
py -3.15 -m pytest -q -m "not docker"
```

Docker-marked tests:

```powershell
py -3.15 -m pytest -q -m docker
```

Current verified baseline:

- 108 offline tests passed
- 4 Docker tests require a supported Docker host

## Pausing Automation

- Add repositories to `PAUSED_REPOS` to pause individual repositories.
- Disable the "Autonomous Repo Maintainer" workflow to stop scheduled runs.
- Use `--dry-run` or set the workflow's `dry_run` input to `true` to prevent
  pushing or opening PRs.
- Set `ALLOW_REPO_CREATION=false` and `AUTO_MERGE_TIER_2=false` for a strict,
  human-reviewed posture.

## Documentation

- [BEGINNER'S GUIDE](PROJECT_GUIDE.txt)
- [PROJECT_AUDIT.md](docs/PROJECT_AUDIT.md)
- [UPGRADE_ROADMAP.md](docs/UPGRADE_ROADMAP.md)
- [ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [SECURITY.md](docs/SECURITY.md)
- [OPERATIONS.md](docs/OPERATIONS.md)
- [CONFIGURATION.md](docs/CONFIGURATION.md)
- [DAILY_AUTOMATION.md](docs/DAILY_AUTOMATION.md)
- [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)
