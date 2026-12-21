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
| `PAUSED_REPOS` | JSON list of `owner/repo` strings to temporarily skip. | `[]` |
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
| `SANDBOX_TIMEOUT_SECONDS` | Timeout for sandbox execution. | `120` |
| `SANDBOX_MEM_LIMIT` | Memory limit for the sandbox (e.g., `512m`). | `512m` |
| `SANDBOX_CPUS` | CPU limit for the sandbox. | `1.0` |
| `SANDBOX_PIDS_LIMIT` | PID limit for the sandbox. | `128` |

## Safety, Budgets & Autonomy
| Variable | Description | Default |
|---|---|---|
| `MAX_PRS_PER_DAY` | Global limit on PRs opened per day. | `3` |
| `MAX_TOKENS_PER_DAY` | Global limit on LLM tokens consumed per day. | `150000` |
| `MAX_TASKS_EVALUATED_PER_REPO` | Max tasks Gemini evaluates per repository run. | `10` |
| `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY` | Max tasks implemented per repository daily. | `3` |
| `MAX_PRS_PER_REPO_PER_DAY` | Max PRs opened per repository daily. | `2` |
| `MAX_GLOBAL_RUNTIME_SECONDS` | Max total runtime for a batch run. | `1800` |
| `MAX_REPO_RUNTIME_SECONDS` | Max runtime per repository. | `600` |
| `MAX_CONCURRENT_REPOSITORIES` | Number of repositories processed in parallel. | `1` |
| `MAX_CI_MONITOR_SECONDS` | Time to wait for CI status checks before timing out. | `900` |
| `AUTO_MERGE_TIER_2` | Automatically merge low-risk PRs (use with caution). | `false` |

## State & Persistence
| Variable | Description | Default |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string (overrides SQLite if set). | |
| `STATE_DB_PATH` | Path to SQLite state database. | `data/agent_state.db` |
| `REPORTS_DIR` | Directory for run reports and artifacts. | `data/reports` |
| `LOCK_TTL_SECONDS` | Time-to-live for repository-level locks in seconds. | `900` |
| `ENABLE_OSV_CHECK` | Enable OSV API dependency vulnerability checks. | `true` |

## Ideas Scaffolder
| Variable | Description | Default |
|---|---|---|
| `IDEAS_REPO` | Repository containing issues used for scaffolding. | |
| `IDEAS_APPROVED_LABEL` | Label marking an issue for automatic scaffolding. | `scaffold-approved` |
| `ALLOW_REPO_CREATION` | Allow the agent to create new repositories. | `false` |
| `NEW_REPOS_PRIVATE_BY_DEFAULT` | Make newly created repos private. | `true` |
| `MAX_REPOS_PER_DAY` | Limit on new repository creations per day. | `1` |

## Control Plane & Security
| Variable | Description | Default |
|---|---|---|
| `CONTROL_PLANE_TOKEN` | Bearer token for authenticating API requests. | |
| `CORS_ALLOWED_ORIGINS` | Comma-separated list of allowed CORS origins. | `http://127.0.0.1:5173,http://localhost:5173` |

## Built-in Scheduler
| Variable | Description | Default |
|---|---|---|
| `SCHEDULER_ENABLED` | Enable the built-in async UTC daily scheduler. | `false` |
| `SCHEDULER_UTC_HOUR` | Hour (0-23) to run the daily task. | `3` |
| `SCHEDULER_UTC_MINUTE` | Minute (0-59) to run the daily task. | `17` |
| `SCHEDULED_DRY_RUN` | Run in dry-run mode when triggered by the scheduler. | `false` |