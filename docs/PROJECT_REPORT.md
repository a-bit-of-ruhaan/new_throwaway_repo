# Autonomous GitHub Repo Maintainer
## Comprehensive Project Report

**Report type:** Implementation, operations, safety, and readiness assessment  
**Repository:** `a-bit-of-ruhaan/new_throwaway_repo`  
**Assessment basis:** Source and workflow inspection, current offline tests, and GitHub status available during this review

> This report describes the code as it exists, not every behavior proposed in the project roadmap. It deliberately separates implemented controls from partial, unverified, or aspirational capabilities. Do not treat it as proof that a live scheduled run has successfully opened a PR.

## 1. Executive summary

Autonomous GitHub Repo Maintainer is a Python application that uses LangGraph to inspect explicitly opted-in GitHub repositories, ask a Gemini model to choose and implement a bounded maintenance task, verify edits in a restricted Docker container, scan changed files for common secrets, and—when not in dry-run mode—publish a feature branch and pull request. Optional components can scaffold new repositories from approved ideas, propose reusable-module extractions, and send Discord notifications.

The codebase contains meaningful safety controls: an explicit repository allowlist, feature-branch checks, protected-branch checks, a fail-closed sandbox/secret-scan gate for the normal Git push path, bounded edit sizes, retry limits, daily budget accounting, and tiered PR policy. The default configuration disables Tier 2 auto-merge and new repository creation.

**Readiness conclusion:** The project is suitable for continued controlled development and human-reviewed testing, but live production readiness has not been demonstrated. The current GitHub PR is still a Draft, the latest observed PR revision does not include one newer local commit, the last known live smoke attempts failed on the old default-branch workflow, Docker-backed tests have not been verified here, and several controls advertised by the CLI/configuration are incomplete or not wired into execution.

## 2. Project identity and purpose

| Item | Observed value |
|---|---|
| Package | `autonomous-github-repo-maintainer` |
| Package version | `0.2.0` in `pyproject.toml` |
| Python floor | Python `>=3.11` |
| Primary model default | `gemini-4-hydrogen` |
| Main application entry point | `python -m src.main` |
| Orchestration | LangGraph `StateGraph` |
| GitHub integration | PyGithub and GitPython |
| Verification isolation | Docker |
| Persistent local state | SQLite budget and lock tables |
| Optional notifications | Discord webhook |

The application is intended to make small, reviewable maintenance changes to repositories that an operator has explicitly opted in. It is not a general-purpose autonomous coding service, and an empty/no-action result is an intended outcome.

### Key terminology

- **Opted-in repository:** `owner/repo` explicitly listed in `OPTED_IN_REPOS`.
- **Feature branch:** An isolated task branch named `ai/<task>-YYYY-MM-DD` (with a numeric suffix if needed).
- **Dry run:** The agent can inspect, plan, edit, verify, and scan locally, but does not publish a branch or PR.
- **Inspect-only:** Stops after inspection; it does not plan or generate code.
- **Tier 3 / Draft PR:** A review-first path used for higher-risk task classes and sensitive file changes.
- **Push gate:** Branch validation plus successful sandbox results and a clean secret scan before the normal Git workspace manager commits/pushes.

## 3. Architecture and repository map

Application code is grouped under `src/`:

| Area | Responsibility |
|---|---|
| `src/config.py` | Central Pydantic Settings model, defaults, environment parsing, and validation |
| `src/logging_config.py` | Structured logging and redaction helpers |
| `src/main.py` | CLI, dependency wiring, scheduling loop, locks, reports, notifications, and optional feature dispatch |
| `src/agent/` | LangGraph workflow, typed state and schemas, repository inspection, prompt construction, model client, dependency checks, and safe file editing |
| `src/guards/` | Branch rules, push gate, secret scanner, daily budgets, and repository locks |
| `src/sandbox/` | Stack detection, sandbox configuration/models, and Docker command execution |
| `src/github_tools/` | GitHub API operations, Git clone/branch/commit/push, repository policy, and task/result models |
| `src/scaffolder/` | Idea parsing, starter templates, repository scaffolding, and extraction proposals |
| `src/notifications/` | Discord notifications and Markdown/JSON summaries |

Other important paths:

- `.github/workflows/agent_cron.yml` — Scheduled and manually dispatched maintenance workflow.
- `.github/workflows/ci.yml` — Unit-test workflow for pushes and pull requests targeting `main`.
- `docker/Dockerfile.python-sandbox` — Custom Python verification image built by the scheduled workflow.
- `tests/` — 18 test files covering unit and integration-style behavior.
- `docs/` — Architecture, configuration, security, operations, troubleshooting, automation, audit, and roadmap notes.
- `PROJECT_GUIDE.txt` — Beginner-oriented guide.
- `README.md` — Current repository overview. It currently labels the project “v1.0,” while package metadata says `0.2.0`; resolve this version/documentation inconsistency before release.
- Root `main.py` — A standalone marks/highest-value example, not the application entry point. Use `src.main`.

## 4. End-to-end maintenance workflow

For a normal repository run, the current graph follows this sequence:

1. **Inspect repository**
   - Verify access through the allowlist.
   - Read repository metadata, up to 10 recent commits, and open issues bearing the configured AI-ready label.
   - Clone or refresh the repository's default branch.
   - Detect Python, Node, or unsupported project structure.
   - Parse recognized dependencies and optionally query OSV.
   - Build a bounded context snapshot for the planner.
2. **Plan task**
   - Ask Gemini for a structured `MaintenancePlan`.
   - Validate that an issue-to-code plan refers to a currently discovered AI-ready issue.
   - Stop without changes if the model recommends no action.
3. **Prepare branch**
   - Create a unique `ai/<slug>-YYYY-MM-DD` branch from the default branch.
4. **Generate changes**
   - Ask Gemini for a structured set of complete file edits.
   - Limit a change set to eight edits.
   - Reject invalid paths/actions through the safe file-editing layer.
   - Retry within the configured retry count after edit or verification failures.
5. **Verify**
   - Run detected checks in Docker with no network, resource limits, and a read-only workspace.
   - Stop at the first failing command.
6. **Scan**
   - Scan changed files for recognized credential patterns and disallowed `.env*` files.
   - Block and reset the working tree when findings are present.
7. **Publish or stop**
   - In dry-run mode, return a dry-run result without pushing or opening a PR.
   - Otherwise classify the diff, apply the PR budget, commit/push via the Git workspace manager, and open a PR.
   - Higher-risk changes are Draft PRs. Tier 2 merge attempts require explicit enablement and passing CI checks.
8. **Report**
   - Print per-repository results.
   - Optionally send Discord notifications, write a GitHub Actions step summary or Markdown summary file, and export JSON.

### Repository context limits

The inspector defaults to at most 35 files, 45,000 characters in total, and 6,000 characters per file. It excludes common generated/cache directories, known binary formats, and sensitive files such as `.env`, private-key files, and SSH keys. It prioritizes README and common project manifests, includes a bounded file tree, up to 10 recent commits, and up to 10 AI-ready issue previews.

These are prompt-context limits, not a complete source-code audit. Unseen files and repository behavior may affect the model's conclusions.

## 5. Task types and actual availability

### Task choices exposed by the CLI and workflow

The CLI and `workflow_dispatch` expose:

- `auto`
- `docs_sync`
- `tests_hygiene`
- `dependency_update`
- `issue_to_code`

In `auto` mode, the planner prompt currently directs Gemini to choose only among `docs_sync`, `tests_hygiene`, `dependency_update`, and `issue_to_code`.

### Additional schema/policy categories

The structured plan and policy models also contain categories including formatting, refactoring, bug fixes, reliability/performance/maintainability improvements, security patches, observability and configuration changes, architecture proposals, and module extraction. Many map to Tier 3. Their presence in enums/schema does **not** mean they are currently exposed as runnable CLI choices or offered in the `auto` planner prompt. Treat these as model/policy vocabulary or extension points, not as verified autonomous task coverage.

### Other optional features

- **Issue-to-code:** Uses open issues with the configured `ai-ready` label and requires the chosen issue number to match an inspected issue.
- **Dependency inspection:** Parses `requirements*.txt`, `[project].dependencies` in `pyproject.toml`, and `dependencies`/`devDependencies` in the root `package.json`; optionally queries OSV for dependencies with recognizable pinned versions.
- **Idea scaffolding:** Reads approved ideas from a configured ideas repository's labeled issues and `ideas.md`, deduplicates by proposed repository name, renders a FastAPI, Next.js, or Python CLI starter, verifies and scans it, and can create a repository when explicitly enabled.
- **Module extraction proposals:** Scans an opted-in repository and can create a proposal issue. This is not the same as extracting and migrating a module automatically.
- **Tier 2 auto-merge:** Disabled by default (`AUTO_MERGE_TIER_2=false`). The GitHub client refuses a blind merge when no checks are configured and waits or blocks when checks have not passed.

## 6. Configuration reference

Configuration is centralized in `src/config.py` using Pydantic Settings; values can come from process environment or `.env`. Secrets should be stored in a secret manager or GitHub Actions secrets, never committed. This report does not include any local secret values.

| Setting / environment name | Purpose and observed default/constraints |
|---|---|
| `APP_ENV` | `development`, `staging`, or `production`; defaults to `development` |
| `LOG_LEVEL` | Structured logging level; defaults to `INFO` |
| `GITHUB_TOKEN` | GitHub API and Git operations; required for maintenance runs |
| `OPTED_IN_REPOS` / `GITHUB_OPTED_IN_REPOS` | Allowlist; accepts a list, JSON array, or comma-separated names |
| `GEMINI_API_KEY` | Model access; required for maintenance runs |
| `GEMINI_MODEL` | Model ID; defaults to `gemini-4-hydrogen` |
| `DISCORD_WEBHOOK_URL` | Optional Discord destination; URL is validated against Discord webhook prefixes |
| `NOTIFY_ON_NO_ACTION` | Controls no-action notifications; defaults to false |
| `NOTIFICATION_TIMEOUT_SECONDS` | Discord timeout; defaults to 10 seconds, validated from 2 to 30 |
| `AUTONOMY_TIER` | `read_only`, `pr_review_required`, or `auto_merge_safe`; defaults to `pr_review_required` |
| `PROTECTED_BRANCHES` | Settings model defaults to `main` and `master`; policy code additionally blocks production/prod/develop, release/*, and hotfix/* |
| `SANDBOX_TIMEOUT_SECONDS` | Per-command timeout; defaults to 120, range 5–600 |
| `SANDBOX_MEM_LIMIT` | Docker memory limit; defaults to `512m` |
| `SANDBOX_CPUS` | CPU limit; defaults to 1.0, range 0.25–4 |
| `SANDBOX_PIDS_LIMIT` | Process limit; defaults to 128, range 16–512 |
| `SANDBOX_MAX_OUTPUT_BYTES` | Captured output cap; defaults to 32,768 bytes |
| `SANDBOX_PYTHON_IMAGE` | Defaults to `python:3.12-slim` |
| `SANDBOX_NODE_IMAGE` | Defaults to `node:22-slim` |
| `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` | Commit identity |
| `AI_READY_LABEL` | Issue-to-code label; defaults to `ai-ready` |
| `TIER2_MAX_DIFF_LINES` | Diff-size threshold; defaults to 120 |
| `WORKSPACE_DIR` | Local clone workspace; defaults to `.workspaces` |
| `MAX_PRS_PER_DAY` / `MAX_PRS_PER_RUN` | PR quota alias; defaults to 3 |
| `MAX_TOKENS_PER_DAY` / `MAX_TOKENS_PER_RUN` | Token quota alias; defaults to 150,000 |
| `AGENT_MAX_RETRIES` | Correction attempts; defaults to 3 |
| `AUTO_MERGE_TIER_2` | Tier 2 auto-merge switch; defaults to false |
| `MAX_TASKS_EVALUATED_PER_REPO` | Declared default 10; enforcement should be verified before relying on it |
| `MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY` | Declared default 3; enforcement should be verified |
| `MAX_PRS_PER_REPO_PER_DAY` | Declared default 2; enforcement should be verified |
| `MAX_GLOBAL_RUNTIME_SECONDS` | Declared default 1,800; CLI override is accepted but not applied to run execution |
| `MAX_REPO_RUNTIME_SECONDS` | Declared default 600; enforcement should be verified |
| `MAX_CONCURRENT_REPOSITORIES` | Defaults to 1; current CLI processes repositories sequentially |
| `MAX_CI_MONITOR_SECONDS` | Declared default 900; bounded CI monitoring is a roadmap item, not an end-to-end implemented workflow |
| `PAUSED_REPOS` | Repository names excluded by the current CLI loop |
| `IDEAS_REPO` | Optional idea source repository; validated as `owner/repo` |
| `IDEAS_APPROVED_LABEL` | Approval label for idea issues; defaults to `scaffold-approved` |
| `ALLOW_REPO_CREATION` | New repository creation switch; defaults to false |
| `NEW_REPOS_PRIVATE_BY_DEFAULT` | Declared default true; verify its use in each creation path |
| `MAX_REPOS_PER_DAY` | New-repository quota; defaults to 1, not a limit on repository inspections |
| `ENABLE_OSV_CHECK` | Enables dependency advisory lookup; defaults to true |
| `STATE_DB_PATH` | SQLite path; optional, otherwise some components use in-memory state or `data/agent_state.db` |

The exact recognized variables and aliases are defined in `src/config.py`; names in older documentation or deployment settings may not be consumed if they do not correspond to a Settings field.

## 7. CLI reference and caveats

Run the application with `python -m src.main`.

| Option | Current behavior |
|---|---|
| `--check` | Reports configuration counts/budget limits and probes Docker health; it does not run maintenance |
| `--test-notify` | Sends a Discord test message; exits nonzero if webhook is absent or delivery fails |
| `--repo OWNER/REPO` | Runs one selected repository; allowlist policy still applies |
| `--all` | Runs configured repositories sequentially in date-rotated order |
| `--task ...` | Restricts the request to one of the five task values listed above |
| `--dry-run` | Runs local inspect/plan/edit/verify/scan but suppresses push/PR |
| `--inspect-only` | Stops after inspection |
| `--no-notify` | Suppresses Discord notifications |
| `--summary-file PATH` | Writes a Markdown run summary |
| `--report PATH` | Exports a JSON run report |
| `--scaffold-ideas` | Processes approved idea sources when configured |
| `--propose-extractions` | Proposes reusable-module extraction issues for selected repos |
| `--status` | Prints current SQLite budget counters |
| `--audit` | Prints a fixed implementation/configuration summary; it is not a live audit |
| `--max-retries N` | Overrides the configured retry count for this invocation |
| `--resume` | Accepted by the parser, but persisted task recovery/resumption is not implemented |
| `--max-runtime N` | Accepted by the parser, but the value is not applied to execution |
| `--verbose` | Accepted by the parser, but does not currently change logging behavior |

The Actions workflow defaults a manual dispatch to `dry_run=true`. The scheduled invocation does not receive that manual input, so it proceeds without `--dry-run` and can publish changes if configuration, credentials, permissions, and all gates allow it.

## 8. Safety controls and their boundaries

### Implemented controls

- **Repository scope:** Normal repository operations validate against the explicit allowlist.
- **Branch policy:** The Git workspace manager requires an `ai/` branch and blocks protected/default, release, and hotfix branches for its normal path.
- **Normal push gate:** `commit_and_push` requires an allowed repository, matching active feature branch, non-empty successful sandbox results, non-empty changes, and a clean scan before staging/committing/pushing.
- **Sandbox isolation:** The runner sets network mode to none, uses a read-only container root filesystem, a read-only workspace by default, drops Linux capabilities, disables privilege escalation, runs as UID/GID 65534, limits memory/CPU/PIDs/time/output, uses a constrained `/tmp`, and removes containers.
- **Edit constraints:** Structured changes use create/update operations, complete file contents, and at most eight edits per generated change set. The file editor validates paths and rejects unsafe edits.
- **Secret scanning:** The deterministic scanner recognizes selected GitHub, Google, AWS, OpenAI, Discord, Slack, Stripe, private-key, database-URI, and `.env*` patterns.
- **Task risk policy:** Dependency changes, issue-to-code, refactoring/security-related categories, and sensitive paths route to Tier 3 human review.
- **Budget control:** SQLite-backed daily accounting exists for PRs, tokens, and new repositories. PR reservation uses an atomic SQLite transaction.
- **Failure handling:** Per-repository exceptions are converted to per-repository error results so the multi-repository loop can continue.
- **Model constraints:** The Gemini integration uses structured output and follows the project rule to read model output through `response.text` and leave temperature unset for Gemini 4.

### Important limitations and residual risks

1. A pattern-based secret scanner cannot prove a repository is secret-free. It can miss unfamiliar formats, encoded credentials, or secrets outside the checked changed files.
2. OSV lookup catches request/response errors, logs a warning, and returns no findings. A failed advisory lookup can therefore resemble “none detected” in the resulting dependency report; the run should not be treated as a successful security audit unless lookup success is separately checked.
3. Dependency parsing is intentionally narrow. It does not comprehensively resolve lockfiles, all optional groups, transitive dependency graphs, or all version expressions.
4. Node verification runs recognized `npm run` scripts but the current detector/runner does not install dependencies first. A clean Node project may fail verification because packages are absent; projects with malformed `package.json` can produce no verification commands.
5. Repository locks are SQLite records with a two-hour expiry and no renewal. Acquisition performs a read and subsequent upsert without an explicit transaction spanning both operations, so simultaneous acquisitions can race. SQLite locking is not a distributed coordination service.
6. Some per-repository/runtime/concurrency/CI settings are declared but are not fully enforced by the current run loop. Sequential execution is used regardless of the configured concurrency value.
7. The workflow's `STATE_DB_PATH` is on a hosted Actions runner, and the inspected workflow has no cache or external persistent database step. A fresh runner can lose budget/lock history between separate workflow runs; daily limits should not be assumed to persist across them.
8. A separate new-repository bootstrap helper explicitly initializes and pushes `main`. This is distinct from normal maintenance branch publishing and conflicts with a strict universal “never push protected branches” interpretation. Keep repository creation disabled until this path is redesigned or explicitly authorized.
9. GitHub issue operations and repository creation are separate write paths; not every GitHub write is governed by one centralized authorization gate.
10. The normal workflow trusts generated code only after sandbox and scan checks, but those checks are not a full security review and do not guarantee semantic correctness.
11. The configured GitHub Actions token is suitable only when it has access to the target repository. Cross-repository allowlists require an appropriately authorized credential; this deployment case has not been verified.
12. The current custom Python sandbox image and standard images must already be available or be pulled. Image pulls require network access outside the isolated container; only container command execution is network-disabled.

## 9. GitHub Actions and deployment

### CI workflow

`.github/workflows/ci.yml` runs for pushes and pull requests targeting `main`, uses Python 3.12, installs `requirements.txt`, and runs:

```text
pytest -v -m "not docker"
```

Its declared permission is `contents: read`.

### Scheduled agent workflow

`.github/workflows/agent_cron.yml`:

- Runs daily at `03:00 UTC`.
- Supports manual dispatch with optional repository/task selection, dry-run, scaffolding, extraction proposals, and inspect-only inputs.
- Uses a non-cancelling workflow concurrency group.
- Has a 30-minute job timeout.
- Builds the Python sandbox image and checks that Gemini key and allowlist variables are present.
- Uses `${{ github.token }}` with `contents`, `pull-requests`, and `issues` write permissions.
- Defaults manual dispatch to dry-run, but scheduled runs are not dry-run by default.
- Supplies a SQLite database path under `data/`; the workflow as inspected does not configure persistent database caching.

The workflow file's presence and the GitHub workflow's active status do not prove that the agent successfully completed a live maintenance run.

### Required operational setup

Before enabling live scheduled writes, an operator needs to:

1. Merge and deploy the intended workflow/source revision to the repository's default branch.
2. Configure `GEMINI_API_KEY` as a GitHub Actions secret.
3. Configure `OPTED_IN_REPOS` as a repository variable using the accepted owner/repo format.
4. Verify the workflow token has access and sufficient permissions for every allowlisted repository.
5. Confirm the Docker daemon and required images are available to the job.
6. Keep `AUTO_MERGE_TIER_2=false` and `ALLOW_REPO_CREATION=false` during initial operation.
7. Run a dry-run/inspect-only workflow dispatch and examine its logs and report.
8. Only then enable scheduled live PR creation with human review.

Never paste credentials into issues, logs, reports, or committed files. Rotate any credential that has been exposed.

## 10. Tests and verification evidence

### Current local validation

The current offline command completed successfully:

```text
py -3.15 -m pytest -q -m "not docker"
108 passed, 4 deselected in 47.49s
```

The four deselected tests are marked as Docker tests and were not part of this run. Docker daemon-backed isolation behavior is therefore not verified by this latest test execution.

### Previously observed evidence

- An earlier CI run passed for a prior PR revision.
- Earlier local checks also recorded 108 offline tests passing.
- Docker-marked tests were skipped when the Docker daemon was unavailable.
- A prior bare-Git-repository test on Windows encountered Git's dubious-ownership protection; that is an environment-specific test setup issue and not evidence of a production runtime failure.
- Earlier live smoke runs against the then-current default-branch workflow failed first on invalid allowlist formatting, then on GitHub API authentication (`401 Bad credentials`). The workflow changes in the open PR were not deployed to `main` at the time, so those failures do not validate the current PR workflow.

### What has not been proven

- Successful live Gemini planning and code generation in GitHub Actions.
- Successful GitHub API access to every configured target repository.
- Docker isolation tests on a running Docker host.
- End-to-end scheduled run producing a valid branch and PR.
- Persistent cross-run budget/lock behavior on hosted Actions.
- Cross-repository token permissions.
- Correctness and stability under concurrent runners.
- Distributed operation with PostgreSQL; PostgreSQL is not implemented as the current state backend.

## 11. Current Git and GitHub status snapshot

Observed while preparing this report:

- Pull request **#2** in `a-bit-of-ruhaan/new_throwaway_repo` is open and Draft.
- The PR head reported by GitHub is `a49649f2aa05f0bd7b7f49b17d616c1241f665e3`.
- The local feature branch is `ai/v2-production-2026-12-17`; local `HEAD` is `4a19cee1c059e981b695491982849d3e9a6a225e`, one commit ahead of `origin/ai/v2-production-2026-12-17`.
- Therefore, the latest local commit is **not included** in the currently observed PR head.
- The PR API returned mergeability `UNKNOWN` at the time of the check. The latest previously recorded CI check was successful on the earlier PR revision; review and merge were not confirmed.
- The local `main` branch also differs from `origin/main` (one commit ahead and three behind in the observed checkout). Do not use this local branch as a clean deployment source without synchronizing and reviewing it.

This is a time-sensitive snapshot, not a promise that GitHub status remains unchanged. The PR must be reviewed and merged before PR-branch workflow changes become active on the default branch.

## 12. Known gaps and recommended work

### P0 — Before calling the system production-ready

1. **Resolve the protected-branch exception:** Remove or explicitly redesign the new-repository bootstrap push to `main`; test every write path against a single branch-policy contract.
2. **Make workflow state persistent or correctly scoped:** Persist budget state externally or document and enforce the actual per-run limits. Add explicit cache restore/save if appropriate, with safe concurrency semantics.
3. **Make failure status explicit:** OSV outage must be represented as “unknown/check failed,” not “no advisories.”
4. **Enforce time and work limits:** Wire global/repository runtime, tasks-per-repository, per-repository PR limits, and CI monitoring into execution—or remove misleading settings and CLI options.
5. **Make recovery real or remove the flag:** Implement durable task checkpoints and `--resume`, or stop advertising recovery.
6. **Harden lock acquisition:** Use an atomic transaction/unique-lock strategy and test simultaneous competing acquisition, expiry, and cleanup.
7. **Exercise live paths safely:** Add staging/test-repository verification for Actions auth, repository access, branch push, PR creation, CI status handling, and notification failure.
8. **Validate Docker tests:** Run the Docker-marked suite on a supported Docker host, including network-isolation checks.
9. **Review current workflow permissions:** Keep permissions minimal and test the actual token on every intended repository boundary.

### P1 — Improve reliability and scope

- Expand stack detection and dependency support, including lockfiles and package installation in a controlled network-enabled dependency preparation phase or prebuilt images.
- Add explicit checks that every non-dry-run plan has at least one enforceable verification command.
- Add end-to-end multi-repository tests for fair ordering, pauses, lock contention, partial failures, reporting, and notification behavior.
- Add state schema versioning and migrations before storing richer task/run records.
- Add a real audit report based on runtime checks rather than static text.
- Reconcile the task enum, CLI choices, planner prompt, docs, and supported task tests.
- Clarify whether “day” quotas mean UTC day and make every storage/runtime honor that boundary.
- Add a release versioning and documentation consistency check (`README` version versus package metadata).

### P2 — Operational maturity

- Add structured dashboards/alerts for run outcomes, provider failures, budget consumption, and deferred work.
- Add retention and privacy rules for repository-derived prompts and reports.
- Document supported permissions for same-repository versus cross-repository operation.
- Add a staging environment with non-production repositories and a documented promotion checklist.
- Consider a true shared database and distributed lock service only if parallel or multi-runner deployment becomes a requirement.

## 13. Overall assessment

The project has a solid modular foundation and several useful safeguards, but its strongest claims—persistent state, comprehensive repository coverage, fully enforced runtime and concurrency limits, durable resume, and proven live autonomous operation—exceed what the current implementation and available evidence establish.

The safest current operating posture is:

- Use `--inspect-only` or `--dry-run` first.
- Keep auto-merge and repository creation disabled.
- Treat all generated PRs as proposals requiring human review.
- Treat OSV failures and untested Docker behavior as unknowns.
- Do not assume budgets persist across GitHub-hosted workflow runs.
- Do not enable cross-repository writes until token access is explicitly tested.

The latest offline suite is green, but that is only one part of production readiness. A merged workflow revision, successful staging end-to-end run, Docker validation, and closure of the P0 gaps are required before describing this agent as production-ready.

## 14. Source references

- Configuration: [`src/config.py`](../src/config.py)
- CLI and scheduling loop: [`src/main.py`](../src/main.py)
- Graph assembly: [`src/agent/graph.py`](../src/agent/graph.py)
- Agent nodes and planning behavior: [`src/agent/nodes.py`](../src/agent/nodes.py)
- Context inventory: [`src/agent/inspector.py`](../src/agent/inspector.py)
- Dependency/OSV scanner: [`src/agent/dependencies.py`](../src/agent/dependencies.py)
- Docker runner: [`src/sandbox/runner.py`](../src/sandbox/runner.py)
- Stack detection: [`src/sandbox/detector.py`](../src/sandbox/detector.py)
- Branch/tier policy: [`src/github_tools/policy.py`](../src/github_tools/policy.py)
- Git push path: [`src/github_tools/git_ops.py`](../src/github_tools/git_ops.py)
- GitHub API and PR handling: [`src/github_tools/client.py`](../src/github_tools/client.py)
- Secret scanner: [`src/guards/secret_scanner.py`](../src/guards/secret_scanner.py)
- Budget accounting: [`src/guards/budget.py`](../src/guards/budget.py)
- Repository lock: [`src/guards/repository_lock.py`](../src/guards/repository_lock.py)
- Workflow: [`.github/workflows/agent_cron.yml`](../.github/workflows/agent_cron.yml)
- CI: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)
- Roadmap: [`UPGRADE_ROADMAP.md`](UPGRADE_ROADMAP.md)
