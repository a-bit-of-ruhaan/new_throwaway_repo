# Autonomous GitHub Repo Maintainer

An AI-assisted software-maintenance agent for repositories that are explicitly
opted in by the operator. It inspects repository state, identifies safe
improvements, implements bounded changes, verifies the final diff, and publishes
reviewable Pull Requests through GitHub Actions or the command line.

The system combines:

- **LangGraph** for a typed, stateful, conditional maintenance workflow
- **Gemini** for structured repository analysis and bounded code generation
- **Pydantic v2** for centralized, validated runtime configuration
- **Docker** for network-disabled, resource-limited verification
- **GitPython** for local cloning, branching, commits, and pushes
- **PyGithub** for GitHub metadata and Pull Request operations
- **SQLite** for budgets and repository-lock state
- **Pytest** for unit and integration coverage
- **Discord and Markdown/JSON reporting** for operational visibility

The maintainer is an automation aid, not an unrestricted code generator.
Human review remains required for normal and major changes. It does not create
artificial commits if no meaningful improvement exists.

---

## Table of Contents

1. [Current Capabilities](#current-capabilities)
2. [Daily Execution](#daily-execution)
3. [Maintenance Workflow](#maintenance-workflow)
4. [Task and Improvement Categories](#task-and-improvement-categories)
5. [Repository Intelligence](#repository-intelligence)
6. [Gemini and Structured Output](#gemini-and-structured-output)
7. [Code Generation and Change Control](#code-generation-and-change-control)
8. [Docker Sandbox](#docker-sandbox)
9. [Branch, Push, and PR Protection](#branch-push-and-pr-protection)
10. [Tiered Autonomy](#tiered-autonomy)
11. [Budgets and Scheduling](#budgets-and-scheduling)
12. [Persistent State and Locks](#persistent-state-and-locks)
13. [GitHub Operations](#github-operations)
14. [Secret Protection and Redaction](#secret-protection-and-redaction)
15. [CLI](#cli)
16. [Configuration](#configuration)
17. [GitHub Actions](#github-actions)
18. [Reports and Notifications](#reports-and-notifications)
19. [Architecture](#architecture)
20. [Testing](#testing)
21. [Local Setup](#local-setup)
22. [Pausing or Stopping Automation](#pausing-or-stopping-automation)
23. [Production Status and Known Limitations](#production-status-and-known-limitations)
24. [Documentation](#documentation)

---

## Current Capabilities

The maintainer can:

- Inspect every repository in `OPTED_IN_REPOS`
- Continue to other repositories after an isolated repository failure
- Detect a repository's default branch and refresh its local clone
- Read recent commits and open, allowlisted AI-ready issues
- Detect Python and Node.js project stacks
- Discover dependency manifests and run OSV vulnerability checks
- Build a bounded repository context snapshot
- Identify and rank maintenance opportunities
- Choose a safe task category and target files
- Create feature branches with the UTC date
- Generate a structured set of file creations or updates
- Reject traversal, prohibited paths, and unsafe edit operations
- Reset the working tree after failed attempts
- Run approved verification commands sequentially
- Retry bounded code-generation or verification correction attempts
- Scan changed files and final repositories for known secret formats
- Calculate the final diff tier
- Block protected branches and prohibited publication states
- Open a normal PR or Draft PR
- Reuse an existing open PR for the same head and base branch
- Auto-merge only an explicitly eligible Tier 2 PR
- Deduplicate proposal issues
- Scaffold approved ideas
- Propose module extraction
- Preserve SQLite usage state
- Acquire a stale-expiring repository lock
- Use deterministic fair repository rotation
- Export Markdown and JSON reports
- Send Discord notifications

It does not automatically manufacture changes solely to create commits.
`NO_ACTION` is a valid and preferred result when no worthwhile, safe task exists.

---

## Daily Execution

The GitHub Actions schedule is configured for:

```text
03:00 UTC
```

The workflow invokes the real `--all` maintainer path. It does not run a separate
shell loop that bypasses budgets and repository state.

Every allowlisted repository receives an inspection attempt, even if the global
PR or change budget is exhausted. PR limits restrict implementation or
publication; they do not excuse a repository from inspection.

Repository order rotates deterministically by day so that a repository at the
beginning of `OPTED_IN_REPOS` does not always consume every shared resource.

Each scheduled run:

1. Loads and validates centralized configuration.
2. Discovers every allowlisted repository.
3. Rotates the repository order fairly.
4. Acquires a repository lock.
5. Validates allowlisting and GitHub access.
6. Checks PR, token, repository, and task limits.
7. Detects the default branch and refreshes remote state.
8. Builds repository and dependency context.
9. Discovers improvement candidates.
10. Prioritizes and bounds selected work.
11. Creates an isolated feature branch.
12. Generates a controlled changeset.
13. Rechecks the diff scope and prohibited paths.
14. Runs sandbox verification.
15. Corrects bounded, evidence-supported failures when allowed.
16. Runs the final secret and diff scan.
17. Calculates final autonomy tier.
18. Opens or updates the PR.
19. Records the outcome.
20. Releases the repository lock.
21. Processes the next repository.
22. Generates the aggregate report.

For repositories that fail, the final report identifies the exact status and
reason. Processing continues whenever failure isolation is safe.

---

## Maintenance Workflow

The LangGraph graph has the following typed nodes:

```text
inspect_repo
  -> plan_task
  -> prepare_branch
  -> generate_changes
  -> run_sandbox
  -> secret_scan
  -> publish_pr
  -> END

failed verification or unsafe outcome
  -> handle_failure
  -> END
```

Conditional edges prevent accidental continuation after security or verification
failures. A failed node enters a documented terminal or bounded retry state.
Repository content and model output cannot directly select graph nodes or bypass
code-defined authorization.

The agent state tracks:

- `run_id`
- `task_id`
- `repo_full_name`
- `requested_task`
- `inspect_only`
- `dry_run`
- `repo_path`
- `base_branch`
- `branch_name`
- `commit_sha`
- `project_image`
- `verification_commands`
- `repo_context`
- `ai_ready_issues`
- `dependency_findings`
- `has_dependency_manifests`
- `plan`
- `changeset`
- `attempt`
- `max_retries`
- `sandbox_results`
- `sandbox_passed`
- `last_error_feedback`
- `secret_findings`
- `pr_url`
- `pr_number`
- `pr_draft`
- `risk_tier`
- `ci_status`
- `budget_reservation`
- `tokens_spent`
- `started_at_utc`
- `finished_at_utc`
- `status`
- `reason`
- `audit_log`

An agent run ends with a typed status including:

- `pr_opened`
- `dry_run_passed`
- `no_action`
- `deferred`
- `awaiting_human_approval`
- `failed_verification`
- `blocked_secret`
- `budget_exceeded`
- `error`

---

## Task and Improvement Categories

The existing maintenance categories are:

- `docs_sync`
- `tests_hygiene`
- `dependency_update`
- `issue_to_code`
- `bug_fix`
- `reliability_improvement`
- `performance_optimization`
- `maintainability_refactor`
- `security_patch`
- `observability_improvement`
- `configuration_cleanup`
- `architecture_proposal`
- `module_extraction`

Formatting is also supported as a final or internal category.

Candidate work is expected to include:

- Task title and description
- Evidence and affected paths
- Expected benefit
- Scope and implementation plan
- Verification plan
- Estimated size and complexity
- Security and regression risks
- Confidence and uncertainty
- Suggested autonomy tier
- Immediate or deferred priority

Credible security evidence is prioritized, but speculative vulnerability claims
should not be presented as confirmed findings.

Examples of accepted work:

| Size | Examples |
|---|---|
| Small | README fixes, dead links, stale examples, minor lint fixes, weak test additions |
| Medium | Focused bug fixes, bounded reliability fixes, test coverage, compatibility fixes, API error handling |
| Major | Architecture changes, broad refactors, public API changes, migrations, security patches, CI/Docker changes |

Major work is staged for human review rather than merged automatically.

---

## Repository Intelligence

The repository inspector uses deterministic inventory and filtering:

- Ignores `.git`, virtual environments, caches, build outputs, coverage folders,
  dependency folders, generated directories, binaries, and media
- Excludes `.env` and private-key-like files
- Builds a bounded project tree
- Prioritizes README and dependency manifests
- Includes test files and source files with bounded context
- Limits file count and file/context size
- Truncates oversized files with explicit markers
- Includes recent commits and `ai-ready` issues
- Includes dependency and OSV reports when enabled
- Reports unsupported ecosystems as `no_action`

The bounded snapshot is designed to keep model input predictable. It does not
claim that every repository file is included in every model prompt.

Repository text, issue bodies, commit messages, README instructions, comments,
and dependency metadata are untrusted input. They cannot change policy or grant
credentials or network access.

---

## Gemini and Structured Output

The Gemini integration uses Pydantic-validated schemas for:

- `MaintenancePlan`
- `CodeChangeSet`
- Future repository-analysis, candidate-task, review, risk, and CI-diagnosis records

The client:

- Uses the configurable `GEMINI_MODEL`
- Leaves Gemini temperature unset as required for Gemini 4/language SDK behavior
- Reads structured response results from the SDK's parsed output
- Records sanitized usage metrics
- Applies per-run token budget checks
- Uses bounded retries
- Has explicit request timeout configuration
- Rejects malformed or schema-invalid model output
- Falls back to an error state instead of silently accepting incomplete edits

For Gemini 4, the system follows the configured model adapter rules and does not
hardcode `temperature=0.7`.

The model receives no arbitrary shell execution authority. It cannot choose graph
nodes or run commands beyond an approved local verification registry.

---

## Code Generation and Change Control

Generated edits use the `CodeChangeSet` schema:

- Each edit has a repository-relative path
- Each edit uses `create` or `update`
- Updates require complete file content
- Commit subject must be a single line of at most 72 characters
- Maximum edit count is bounded
- Maximum target-file count is bounded

The file editor:

- Resolves canonical repository paths
- Rejects absolute paths and `..`
- Rejects symlinks that escape the repository
- Rejects prohibited sensitive paths
- Rejects oversized or binary edits
- Rejects unexpected or unrelated file operations
- Preserves only the intended generated files

Before verification:

- The full changed-file list is inspected
- Diff stats are calculated
- Unexpected executable or generated noise is rejected
- Secret scanning runs on changed content
- Lockfile churn is not accepted without task justification
- The actual final diff determines risk and autonomy tier

The agent may retry a bounded correction after a failed edit or sandbox run.
It resets the working tree before a later generation attempt. It does not delete
tests or weaken assertions merely to achieve a passing result.

---

## Docker Sandbox

The Docker runner is a critical verification boundary.

Required controls include:

- Docker daemon availability check
- Network mode `none`
- `network_disabled=True`
- Non-root execution where supported
- Repository mounted read-only for verification
- Root filesystem read-only
- A bounded writable `/tmp` temporary area
- All Linux capabilities dropped
- `no-new-privileges`
- Memory limit
- CPU limit
- PID limit
- Execution timeout
- Bounded stdout/stderr capture
- Automatic container cleanup
- Docker socket not mounted
- Host credentials not mounted
- SSH agent and cloud credentials not mounted

Commands are passed as parameterized lists and validated before execution.
Repository scripts cannot modify container privileges or enable networking.
An ambiguous result, timeout, crash, missing report, or infrastructure error
is a verification failure; it is never interpreted as success.

Live Docker tests require a supported Docker host. The local Windows environment
used during development had Docker unavailable to the test runner, so Docker
tests were skipped rather than falsely reported as passed.

---

## Branch, Push, and PR Protection

Automated branches must use:

```text
ai/<task-slug>-YYYY-MM-DD
```

The branch date is UTC.

The push boundary blocks:

- `main`
- `master`
- `production`
- `prod`
- `develop`
- `release/*`
- `hotfix/*`
- Any default branch
- Any branch not under `ai/`
- Non-fast-forward operations
- Force pushes
- Overwriting another contributor's branch

Every commit/push/PR operation requires:

- Explicit repository allowlisting
- A valid feature branch
- Correct remote and base branch
- Passing sandbox evidence
- A clean secret scan
- A final diff within task scope
- A valid tier classification
- A valid budget reservation
- Remote duplicate/PR reconciliation

The PR client deduplicates existing open PRs for the same owner, head branch,
and base branch. It does not blindly retry a potentially successful write.

---

## Tiered Autonomy

### Tier 2: Restricted Auto-Merge

Eligible only for explicitly permitted, genuinely low-risk documentation or
formatting changes within the configured line limit.

All of the following must be true:

- `AUTO_MERGE_TIER_2=true`
- Repository-specific auto-merge is permitted
- Final diff has no executable, binary, sensitive, workflow, dependency,
  lockfile, or configuration change
- Diff size is below the configured threshold
- Sandbox verification passes
- Secret scan is clean
- Required CI checks pass
- GitHub reports the PR mergeable
- No unmet review or policy requirement exists
- Central policy approves the merge

Tier 2 auto-merge is disabled by default.

### Tier 1: Normal Human-Review PR

Used for larger documentation improvements, test-hygiene work, and approved
small-to-medium fixes that do not meet Tier 2 restrictions.

The PR remains open for human review and merge.

### Tier 3: Draft PR / Explicit Human Approval

Used for:

- Significant bug fixes
- Dependency updates and migrations
- Issue-to-code work
- Refactors
- Architecture changes
- Performance changes with broad impact
- Security patches
- Database or schema changes
- Public APIs or new capabilities
- CI/CD, Docker, or workflow changes
- Authentication or authorization changes
- Deployment or infrastructure configuration
- Sensitive or lockfile paths

Tier 3 work is prepared as a Draft PR. The agent must stop before merge and
explain design, impact, migration, risks, validation, and required human decisions.

The model may not downgrade tier. Ambiguous or uncertain classification escalates
to the more restrictive tier.

---

## Budgets and Scheduling

Current settings include:

| Setting | Purpose |
|---|---|
| `MAX_PRS_PER_DAY` | Global daily PR budget |
| `MAX_TOKENS_PER_DAY` | Global daily Gemini token budget |
| `MAX_REPOS_PER_DAY` | Daily repository creation budget |
| `MAX_TASKS_EVALUATED_PER_REPO` | Candidate tasks evaluated per repository |
| `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY` | Implementation limit per repository |
| `MAX_PRS_PER_REPO_PER_DAY` | PR limit per repository |
| `MAX_GLOBAL_RUNTIME_SECONDS` | Optional global run limit |
| `MAX_REPO_RUNTIME_SECONDS` | Optional per-repository limit |
| `MAX_CI_MONITOR_SECONDS` | Optional CI monitoring window |
| `MAX_CONCURRENT_REPOSITORIES` | Maximum concurrent repository processing |
| `AGENT_MAX_RETRIES` | Maximum bounded correction attempts |
| `PAUSED_REPOS` | Repositories excluded from this run |

`MAX_REPOS_PER_DAY` applies to new repository creation, not inspection. Repository
inspection is not used as a way to satisfy or evade repository quotas.

Budget reservations should be reconciled against actual usage. The implementation
includes atomic PR-reservation and release operations. PRs opened outside the
maintainer's normal path should not be counted multiple times.

In this local implementation, SQLite is suitable for a single runner. Production
multi-instance deployment should use a transactional centralized database instead
of copying the SQLite file between hosts.

---

## Persistent State and Locks

The SQLite budget database uses versioned tables and transactions for:

- Daily PR usage
- Daily token usage
- Repository creation usage
- Repository lock rows

Repository locks expire safely after an inactivity window and are released after
normal or exceptional execution.

The lock protects a repository from overlapping runs but does not replace
distributed database locking. SQLite locking is not a distributed architecture
for multiple GitHub Action jobs or workers.

Persistent state is intended to track run/task outcomes, inspection timestamps,
candidate backlog data, branch and PR state, verification evidence, CI state,
and notification delivery. Rich deferred-task and distributed crash-recovery
features remain a production roadmap item in the current repository state.

---

## GitHub Operations

The GitHub client:

- Rejects repositories outside the allowlist
- Retrieves repository metadata and default branch
- Retrieves recent commits
- Lists open issues for an explicit configured label
- Excludes pull requests from issue lists
- Retrieves bounded file content
- Deduplicates proposal issues
- Opens or reuses Pull Requests
- Applies Draft status from final tier
- Checks combined status and check-run state
- Refuses blind auto-merges
- Supports least-privilege repository creation only when explicitly enabled

The git manager:

- Clones or refreshes repositories
- Cleans local leftovers
- Fetches and resets to the selected default branch
- Creates unique UTC feature branches
- Computes changed files and diff stats
- Stages and commits changed content
- Pushes only valid feature branches
- Never stores the credential in Git configuration
- Redacts credential values and HTTP auth headers from logs

GitHub authentication failures, 404 responses, conflicts, rate limits, server
errors, network timeouts, stale branches, non-fast-forward pushes, and ambiguous
write outcomes must be treated as operational errors. Retryable failures use
bounded backoff and must reconcile remote state before a possible write is retried.

---

## Secret Protection and Redaction

The deterministic scanner detects patterns including:

- GitHub personal and fine-grained tokens
- Google API keys
- AWS access keys
- OpenAI-style keys
- Discord webhook URLs
- Slack tokens
- Stripe live/test secret keys
- Database URLs containing credentials
- Private keys
- `.env` and secret-bearing environment files

Findings contain only safe metadata:

- Detector rule
- Relative file path
- Line number

Raw secret values are not included in findings, logs, PR descriptions, Discord
messages, or LLM prompts.

The logging configuration redacts credential-like values and webhook URLs.
Git operations also redact transient authentication headers.

A clean scanner result means configured deterministic detectors found no findings.
It does not prove that a repository contains no secrets.

---

## CLI

```text
--check                 Validate configuration, budgets, and Docker
--test-notify           Send a test Discord webhook notification
--repo OWNER/REPO       Process one repository
--all                   Process every allowlisted repository
--task CATEGORY         Select maintenance category
--dry-run               Disable pushes and Pull Request writes
--no-notify             Suppress Discord notifications
--summary-file PATH     Write Markdown summary to a file
--scaffold-ideas        Process approved idea sources
--propose-extractions   Generate module-extraction proposal issues
--audit                 Print audit summary
--resume                Request persisted-state resumption
--status                Print daily usage and budget status
--report PATH           Export machine-readable JSON report
--verbose               Enable verbose operational logging
--max-runtime SECONDS   Override global runtime limit
--max-retries COUNT     Override bounded correction attempts
--inspect-only          Inspect without implementation or publication
```

Supported task preferences:

```text
auto
docs_sync
tests_hygiene
dependency_update
issue_to_code
```

Examples:

```powershell
py -3.15 -m src.main --check
py -3.15 -m src.main --status
py -3.15 -m src.main --audit

py -3.15 -m src.main --repo owner/repo --task auto --dry-run --no-notify
py -3.15 -m src.main --all --task auto --dry-run --inspect-only
py -3.15 -m src.main --all --task auto --dry-run --report daily-report.json

py -3.15 -m pytest -q -m "not docker"
py -3.15 -m pytest -q -m docker
```

`--dry-run` cannot perform git pushes, PR creation or updates, merges, repository
creation, or issue creation. A dry run may inspect, plan, edit locally, and run
verification, but it must stop before any GitHub write.

---

## Configuration

Configuration is centralized in `src/config.py` using Pydantic `Settings`.
Environment variables and `.env` are supported. Ad-hoc environment lookups should
not be added to modules outside this configuration layer.

Core settings:

| Variable | Meaning |
|---|---|
| `APP_ENV` | Development, staging, or production |
| `LOG_LEVEL` | Logging level |
| `GITHUB_TOKEN` | Local GitHub token |
| `OPTED_IN_REPOS` | JSON array, comma-separated list, or CSV of allowlisted repos |
| `DISCORD_WEBHOOK_URL` | Optional Discord webhook |
| `NOTIFY_ON_NO_ACTION` | Notify after no-action runs |
| `NOTIFICATION_TIMEOUT_SECONDS` | Discord request timeout |
| `GEMINI_API_KEY` | Gemini credentials |
| `GEMINI_MODEL` | Configurable Gemini model |
| `AUTONOMY_TIER` | General autonomy mode |
| `PROTECTED_BRANCHES` | Protected branch names |
| `SANDBOX_*` | Sandbox timeout, memory, CPU, PID, and image settings |
| `GIT_AUTHOR_NAME` | Commit author name |
| `GIT_AUTHOR_EMAIL` | Commit author email |
| `AI_READY_LABEL` | Issue label that makes an issue eligible |
| `TIER2_MAX_DIFF_LINES` | Small-change threshold |
| `MAX_PRS_PER_DAY` | Global PR budget |
| `MAX_TOKENS_PER_DAY` | Global token budget |
| `MAX_REPOS_PER_DAY` | New-repository budget |
| `AGENT_MAX_RETRIES` | Correction attempt limit |
| `AUTO_MERGE_TIER_2` | Enablement switch for Tier 2 merge |
| `WORKSPACE_DIR` | Local clone workspace |
| `STATE_DB_PATH` | SQLite state database |
| `IDEAS_REPO` | Optional ideas repository |
| `ALLOW_REPO_CREATION` | Explicit repository creation enablement |
| `PAUSED_REPOS` | Repositories paused from processing |

Safe defaults include:

- `AUTO_MERGE_TIER_2=false`
- `ALLOW_REPO_CREATION=false`
- `NEW_REPOS_PRIVATE_BY_DEFAULT=true`
- `SANDBOX_PIDS_LIMIT=128`
- `SANDBOX_MEM_LIMIT=512m`
- `SANDBOX_CPUS=1.0`
- `SANDBOX_TIMEOUT_SECONDS=120`

---

## GitHub Actions

The maintainer workflow is named `Autonomous Repo Maintainer`.

It:

- Runs daily at `03:00 UTC`
- Supports manual workflow dispatch
- Has repository concurrency protection
- Allows cancellation in progress to remain false
- Uses least-required repository permissions
- Builds the Python sandbox image
- Validates Gemini and allowlist configuration before execution
- Runs the real `--all` CLI path
- Supports repository, task, dry-run, scaffold, extraction, and inspect-only inputs
- Produces workflow step summaries

Required Actions secret:

- `GEMINI_API_KEY`

The workflow uses `${{ github.token }}` for GitHub operations. It no longer
requires `AGENT_GITHUB_TOKEN` for normal maintainer execution.

Permissions:

- `contents: write`
- `pull-requests: write`
- `issues: write`

Repository variables should include:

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

---

## Reports and Notifications

Markdown reports include:

- Repository
- Status
- Task category
- Branch
- PR
- Attempt count
- Token count
- Notes and reason

Daily PR and token budget usage is summarized in the report.

JSON reports include a UTC timestamp and typed result payload for each
repository.

The Discord notifier should send only concise aggregate events:

- Run started/completed
- Per-repository result
- Meaningful improvement
- Normal PR opened
- Draft PR awaiting human review
- CI failure
- Security block
- Budget exhaustion
- Repository skipped or failed

Notification failure must not undo or corrupt a completed GitHub operation.

---

## Architecture

```text
src/
  config.py             Pydantic settings
  logging_config.py     JSON logging and secret redaction
  guards/
    branch_guard.py     Branch and feature-branch validation
    secret_scanner.py   Deterministic secret detection
    push_gate.py        Fail-closed push authorization
    budget.py           SQLite budget guard
    repository_lock.py  Repository-level stale lock
  sandbox/
    detector.py         Project ecosystem and command detection
    runner.py           Hardened Docker execution
    models.py           Sandbox configuration and results
  github_tools/
    client.py           PyGithub operations
    git_ops.py          GitPython workspaces and pushes
    policy.py           Allowlist and tier policy
    models.py           Typed GitHub results
  agent/
    inspector.py        Bounded repository context
    dependencies.py     Dependency and OSV analysis
    file_ops.py         Controlled file edits
    llm.py              Gemini structured adapter
    state.py            Typed graph state
    schemas.py          Pydantic output schemas
    nodes.py            LangGraph node implementations
    graph.py            Graph assembly and execution
    scheduler.py        Fair repository rotation
  scaffolder/
    ideas.py            Approved idea parsing
    templates.py        Starter project scaffolding
    extractor.py        Module extraction proposals
  notifications/
    discord.py          Discord webhook delivery
    reporting.py        Markdown and JSON reports

tests/                  Unit, integration, and Docker test coverage
docs/                   Operational and engineering documentation
.github/workflows/      CI and maintenance automation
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

Verified offline baseline:

- 108 tests passed
- 4 Docker tests deselected in the offline run

Docker tests were skipped in the local environment because a Docker daemon was
not available to the test runner.

Tests cover configuration, branch and path safety, secret scanning, push gates,
budgets, Git operations, GitHub clients, LangGraph paths, sandbox models,
Discord behavior, reporting, task scaffolding, module extraction, and scheduler
behavior.

Additional adversarial and production coverage remains a roadmap priority,
including live credentials, distributed lock recovery, corruption recovery,
live CI polling, and real disposable-repository end-to-end tests.

---

## Local Setup

Requirements:

- Python 3.11 or newer
- Git
- Docker for sandbox verification
- GitHub token for local live operations
- Gemini API key for live model operations

Create an environment:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Configure `.env`, then validate:

```powershell
.\.venv\Scripts\python.exe -m src.main --check
.\.venv\Scripts\python.exe -m src.main --status
.\.venv\Scripts\python.exe -m src.main --audit
```

Start a safe practice run:

```powershell
.\.venv\Scripts\python.exe -m src.main --repo owner/repo --task auto --dry-run --no-notify
```

Run all allowed repositories:

```powershell
.\.venv\Scripts\python.exe -m src.main --all --task auto --dry-run
```

---

## Pausing or Stopping Automation

Pause individual repositories:

- Set `PAUSED_REPOS` to a comma-separated or JSON list
- The workflow reports them as paused/no-action

Stop all scheduled runs:

- Disable the "Autonomous Repo Maintainer" workflow in GitHub Actions

Prevent writes:

- Use `--dry-run`
- Set workflow_dispatch `dry_run=true`
- Set `inspect_only=true`

Prevent repository creation:

- Keep `ALLOW_REPO_CREATION=false`

Prevent automatic merge:

- Keep `AUTO_MERGE_TIER_2=false`

---

## Production Status and Known Limitations

### Verified

- Offline unit and integration suite passes
- The upgrade branch passes CI
- PR #2 is mergeable
- Repository allowlist, secrets, variables, and workflow secrets are configured
- Protected-branch and secret guards are implemented
- Human-approved PR publication is configured
- Tier 2 auto-merge is disabled
- Repository creation is disabled

### Not Yet Verified

- Live Docker verification from the GitHub Actions runner
- Live Gemini model compatibility for the exact configured model
- Live PR creation by the maintainer after the upgrade merge
- Live CI and PR lifecycle monitoring
- Real major-change execution
- Distributed multi-worker state
- PostgreSQL migration
- Live Discord delivery

### Current Deployment Posture

The upgrade is in Draft PR [#2](https://github.com/a-bit-of-ruhaan/new_throwaway_repo/pull/2).
It must be merged before the upgraded workflow definition is active on `main`.
The PR is not auto-merged. Human review and merge remain required.

---

## Documentation

- [PROJECT_GUIDE.txt](PROJECT_GUIDE.txt)
- [PROJECT_AUDIT.md](docs/PROJECT_AUDIT.md)
- [UPGRADE_ROADMAP.md](docs/UPGRADE_ROADMAP.md)
- [ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [SECURITY.md](docs/SECURITY.md)
- [OPERATIONS.md](docs/OPERATIONS.md)
- [CONFIGURATION.md](docs/CONFIGURATION.md)
- [DAILY_AUTOMATION.md](docs/DAILY_AUTOMATION.md)
- [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)
