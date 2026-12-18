# Upgrade Roadmap

## Completed in V2 Upgrade
1. Added fair daily repository rotation and per-repository stale locks.
2. Removed PR-budget blocking from repository inspection.
3. Added inspect-only mode, status reporting, audit mode, JSON report export, and retry/runtime CLI controls.
4. Added repository-run metadata fields to the typed agent state.
5. Added atomic PR reservation and release in the SQLite budget guard.
6. Expanded structured task and status models.
7. Added additional deterministic secret patterns.
8. Expanded configuration for runtime, task, PR, concurrency, CI, and paused-repository controls.
9. Updated the scheduled workflow for `--all`, least-privilege permissions, and isolated repository processing.

## Next Priority
- Persist repository inspection hashes and candidate/deferred task queues.
- Add a versioned state migration module for rich run/task records.
- Add bounded CI polling and machine-readable CI status.
- Add independent diff review stages and final diff scope validation.
- Add comprehensive multi-repository integration tests.
- Add PostgreSQL deployment guidance for distributed operation.

## Deferred Platform Work
Live provider, Docker, and distributed database verification remains subject to credentials and host support.
