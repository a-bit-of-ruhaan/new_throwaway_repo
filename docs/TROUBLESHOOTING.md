# Troubleshooting Guide (v0.2.0)

This guide covers common issues and resolution steps for the Autonomous GitHub Repo Maintainer.

## LLM & Gemini Failures

### 504 Gateway Timeouts or 429 Quota Exhaustion
The engine (as of v0.2.0) includes automatic failover logic. If the primary `GEMINI_API_KEY` hits a quota limit (429), authentication error (401/403), or a gateway timeout (504), it will automatically cycle through available backup keys.

**Resolution:**
- Ensure you have configured `GEMINI_API_KEY_BACKUP_1` through `GEMINI_API_KEY_BACKUP_4` in your `.env` or CI secrets.
- Check [Google AI Studio](https://aistudio.google.com/) for individual key status.
- If all keys fail, the agent will log a `ResourceExhausted` error and terminate the current task safely to prevent inconsistent state.

### Unexpected Output or Parsing Errors
The agent uses Pydantic for strict structured output. If the model returns malformed JSON or fails to follow the schema:
- The agent will automatically retry up to `AGENT_MAX_RETRIES` (default: 3).
- Check `LOG_LEVEL=DEBUG` in your environment to see the raw response from the LLM.

## Docker Sandbox Failures

### Fail-Closed Docker Probe
In version 0.2.0+, the `RunManager` performs a "fail-closed" probe of the Docker daemon before starting any maintenance task. If the daemon is unreachable or the socket is not mounted, the run will not proceed.

**Resolution:**
- **Local Execution:** Ensure Docker Desktop or the Docker daemon is running.
- **Production/Docker-in-Docker:** Ensure `/var/run/docker.sock` is correctly mounted into the maintainer container.
- **CI (GitHub Actions):** Verify that the `Build Python sandbox image` step succeeded before the maintenance run starts.

### Sandbox Execution Timeouts
The sandbox has a hard timeout (default 120s) to prevent infinite loops or hung tests.
- If your project has a very large test suite, increase `SANDBOX_TIMEOUT_SECONDS` in your configuration.

### Stack Detection Failures
If the agent cannot find `pytest` or `npm test`, it may fail to verify changes.
- Ensure your repository has standard configuration files like `pyproject.toml`, `requirements.txt`, or `package.json` with a valid `test` script.

## GitHub & Permissions

### "Repository not found" or 404 Errors
- Ensure the repository is explicitly listed in `OPTED_IN_REPOS`.
- Verify your `GITHUB_TOKEN` has `repo` scope for private repositories.

### Push Blocked by Guard
The `branch_guard.py` and `push_gate.py` are strictly fail-closed.
- **Protected Branches:** The agent will NEVER push to `main`, `master`, or other protected branches. It exclusively uses `ai/` feature branches.
- **Secret Findings:** If the `secret_scanner` detects a potential token, API key, or private key in the diff, the push will be blocked. Check the logs for `SecretScanner finding: <pattern>`.

## State & Budgets

### Repository is Locked
If a previous run crashed, a repository might remain locked in the SQLite/Postgres state to prevent concurrent modifications.
- Locks expire automatically after `LOCK_TTL_SECONDS` (default: 900s).
- You can manually clear a lock via the Control Plane UI or by deleting the entry in the `repository_locks` table in your database.

### Daily Budget Exhausted
The `BudgetGuard` tracks PRs, tokens, and tasks globally and per repository.
- If the agent stops with a budget message, check `MAX_PRS_PER_DAY` or `MAX_TOKENS_PER_DAY` in your settings.
- Usage stats are resettable at UTC midnight or viewable in the Control Plane UI.