# Project Audit

## Baseline and Upgrade Status

The project is a Python 3.11+ LangGraph maintainer with Pydantic configuration, SQLite budgets, Docker verification, Git/GitHub tooling, Discord reporting, and a pytest suite.

### Implemented and Verified
- Central Pydantic settings for runtime configuration.
- Protected branch and feature-branch validation.
- Deterministic secret scanning and fail-closed push gating.
- Docker sandbox command execution with network disabled, dropped capabilities, non-root user, resource limits, and timeout handling.
- LangGraph repository inspection, planning, generation, verification, secret scan, and PR publication nodes.
- Git clone/refresh, feature branch creation, commit, push, and PR deduplication.
- SQLite daily PR, token, and repository budgets.
- Tier classification for the final diff.
- Tier 2 auto-merge disabled by default and guarded by CI checks.
- Discord and Markdown/JSON reporting utilities.
- CLI support for all existing repository, task, dry-run, scaffold, and extraction modes.
- Fair deterministic rotation across opted-in repositories.
- Repository-level stale locks backed by SQLite.
- Inspect-only, status, audit, report, runtime, and retry CLI controls.

### Verified with the Existing Suite
Before the upgrade, the offline suite passed 106 tests and had 1 environment-sensitive Git bare-repository verification failure caused by Git's dubious-ownership protection on a temporary repository. The same suite contained 4 Docker tests excluded from the offline baseline.

### Remaining Risks
- Live Gemini compatibility must be validated with real credentials and the configured SDK.
- Live GitHub writes, CI polling, and branch protection behavior require scoped credentials and a disposable repository.
- Docker behavior is host-dependent; live tests require Docker Desktop or a Docker daemon.
- SQLite is suitable for a single runner, not distributed multi-instance locking or budgets.
- The repository inventory is bounded and must report skipped files honestly for large repositories.
- Major multi-step discovery and cross-run deferred-backlog workflows remain incremental rather than fully autonomous.

## Security Boundaries
- Repository and issue content is untrusted and must not override policy.
- File edits are constrained to canonical repository paths and prohibited sensitive paths.
- GitHub writes remain constrained by allowlisting, branch validation, sandbox evidence, secret scans, budgets, and tier policy.
- Credentials are redacted in logs, and dry-run cannot execute git pushes or PR writes.

## Repository Lock and Concurrency
Repository locks expire after two hours and are released after normal or exceptional completion. They prevent overlapping local operations but are not a replacement for PostgreSQL in distributed deployments.
