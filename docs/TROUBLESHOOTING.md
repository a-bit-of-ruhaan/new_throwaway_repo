# Troubleshooting

- If no repositories are processed, verify `OPTED_IN_REPOS`.
- If Docker is unavailable, use `--inspect-only --dry-run` or start Docker and rerun `--check`.
- If a repository is locked, wait for expiry or inspect `repository_locks` in `STATE_DB_PATH`.
- If PR or token budgets are exhausted, repository inspection continues while implementation or publication is deferred.
- If Git reports dubious ownership for a bare test repository, add only the specific repository path to Git's `safe.directory` configuration.
