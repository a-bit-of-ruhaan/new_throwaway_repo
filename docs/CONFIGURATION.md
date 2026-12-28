# Configuration Reference

All settings are loaded via `src/config.py` using Pydantic Settings. They can be set as environment variables or via a `.env` file in the project root.

## General Settings
| Variable | Description | Default |
|---|---|---|
| `APP_ENV` | Application environment (`development`, `production`). | `development` |
| `LOG_LEVEL` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`). | `INFO` |

## GitHub & Notifications
| Variable | Description | Default |
|---|---|---|
| `GITHUB_TOKEN` | GitHub Personal Access Token or App Token. | |
| `OPTED_IN_REPOS` | JSON list of `owner/repo` strings allowed for modification. | `[]` |
| `DISCORD_WEBHOOK_URL` | Optional Discord webhook for notifications. | |
| `NOTIFY_ON_NO_ACTION` | Send notification even if no changes were made. | `false` |

## Gemini LLM Settings
| Variable | Description | Default |
|---|---|---|
| `GEMINI_API_KEY` | Primary Google AI Studio API Key. | |
| `GEMINI_API_KEY_BACKUP_1..4` | Backup keys for automatic failover on quota/auth errors. | |
| `GEMINI_MODEL` | Gemini model name (e.g., `gemini-4-hydrogen`). | `gemini-4-hydrogen` |
| `AUTONOMY_TIER` | Operation mode: `dry_run`, `pr_review_required`, or `full_autonomy`. | `pr_review_required` |

## Docker Sandbox Settings
| Variable | Description | Default |
|---|---|---|
| `SANDBOX_PYTHON_IMAGE` | Docker image for Python verification. | `python:3.12-slim` |
| `SANDBOX_NODE_IMAGE` | Docker image for Node.js verification. | `node:22-slim` |
| `SANDBOX_TIMEOUT_SECONDS` | Maximum seconds for sandbox execution. | `120` |
| `SANDBOX_MEM_LIMIT` | Memory limit for Docker container. | `512m` |
| `SANDBOX_CPUS` | CPU limit for Docker container. | `1.0` |
| `SANDBOX_PIDS_LIMIT` | PID limit for Docker container. | `128` |

## Safety, Budgets & Autonomy
| Variable | Description | Default |
|---|---|---|
| `MAX_PRS_PER_DAY` | Max Pull Requests allowed globally per day. | `3` |
| `MAX_TOKENS_PER_DAY` | Max Gemini tokens consumed globally per day. | `150000` |
| `AUTO_MERGE_TIER_2` | Automatically merge low-risk Tier 2 PRs. | `false` |
| `MAX_TASKS_EVALUATED_PER_REPO` | Max candidates inspected per repo run. | `10` |
| `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY` | Max implementation attempts per repo per day. | `3` |
| `MAX_PRS_PER_REPO_PER_DAY` | Max PRs opened for a single repo per day. | `2` |
| `MAX_GLOBAL_RUNTIME_SECONDS` | Total budget for the entire batch run. | `1800` |
| `MAX_REPO_RUNTIME_SECONDS` | Total budget for a single repository. | `600` |
| `MAX_CONCURRENT_REPOSITORIES` | Number of repositories processed at once. | `1` |
| `MAX_CI_MONITOR_SECONDS` | How long to wait for status checks before reporting. | `900` |
| `PAUSED_REPOS` | JSON list of `owner/repo` strings to temporarily skip. | `[]` |

## Ideas, OSV & Persistence
| Variable | Description | Default |
|---|---|---|
| `IDEAS_REPO` | Repository `owner/repo` to scan for approved ideas. | |
| `IDEAS_APPROVED_LABEL` | Label marking issues ready for scaffolding. | `scaffold-approved` |
| `ALLOW_REPO_CREATION` | Allow the agent to create new repositories. | `false` |
| `NEW_REPOS_PRIVATE_BY_DEFAULT` | New repos are created as private. | `true` |
| `MAX_REPOS_PER_DAY` | Max new repos allowed globally per day. | `1` |
| `ENABLE_OSV_CHECK` | Check dependencies against OSV vulnerabilities. | `true` |
| `DATABASE_URL` | PostgreSQL connection string (overrides SQLite). | |
| `STATE_DB_PATH` | Path to the SQLite state database. | `data/agent_state.db` |
| `REPORTS_DIR` | Directory to save run reports. | `data/reports` |
| `LOCK_TTL_SECONDS` | Seconds before a repository lock is considered stale. | `900` |

## Control Plane & Security
| Variable | Description | Default |
|---|---|---|
| `CONTROL_PLANE_TOKEN` | Bearer token for local API authentication. | |
| `CORS_ALLOWED_ORIGINS` | Comma-separated list of allowed origins. | `http://127.0.0.1:5173,http://localhost:5173` |

## Scheduler Settings
| Variable | Description | Default |
|---|---|---|
| `SCHEDULER_ENABLED` | Enable the built-in async UTC scheduler. | `false` |
| `SCHEDULER_UTC_HOUR` | UTC hour to start the daily run. | `3` |
| `SCHEDULER_UTC_MINUTE` | UTC minute to start the daily run. | `17` |
| `SCHEDULED_DRY_RUN` | Run in dry-run mode when triggered by scheduler. | `false` |