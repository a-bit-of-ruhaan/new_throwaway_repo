# Troubleshooting Guide

This guide covers common issues, safety constraints, and reliability mechanisms for the Autonomous GitHub Repo Maintainer.

## LLM & API Connectivity

### Gemini 504 Gateway Timeout
**Symptom:** Logs show `504 Gateway Timeout` during LLM interactions.
**Resolution:** This is a transient server-side error from the Google Gemini API. The system handles this automatically:
- **Failover Logic:** Upon encountering a `504` error (or `429`, `503`, `401`, `403`), the `GeminiLLMClient` immediately switches to the next available backup key.
- **Configuration:** To maximize reliability, ensure you have configured multiple backup keys in your `.env` file (`GEMINI_API_KEY_BACKUP_1` through `GEMINI_API_KEY_BACKUP_4`).

### Quota & Rate Limits (429 / ResourceExhausted)
**Symptom:** Logs indicate `429 Too Many Requests` or `ResourceExhausted` errors.
**Resolution:** 
- The agent will automatically cycle through all 5 configured keys (1 primary + 4 backups) before giving up.
- Check your `MAX_TOKENS_PER_DAY` setting in your configuration to ensure you aren't self-throttling too aggressively.

### LLM Key Failover Mechanism
The system implements a robust multi-key failover strategy:
1. **Primary Key:** `GEMINI_API_KEY` is tried first.
2. **Backups:** If the primary fails due to auth (401/403), quota (429), or server timeouts (including 504/503), it sequentially tries `GEMINI_API_KEY_BACKUP_1` through `GEMINI_API_KEY_BACKUP_4`.
3. **Reliability:** This self-healing capability ensures that daily maintenance tasks can continue even during temporary regional outages or quota exhaustion on a single key.

## Docker Sandbox & Verification

### Test Failures in Sandbox
**Symptom:** The agent generates changes, but the "Verify Changes" node fails.
**Resolution:** 
- **Inspect Logs:** Use the Control Plane UI or check structured logs for the specific stdout/stderr from the container.
- **Network Isolation:** Remember that the sandbox has **no internet access**. If your tests depend on external APIs, they must be mocked.
- **Image Requirements:** Ensure the `SANDBOX_PYTHON_IMAGE` or `SANDBOX_NODE_IMAGE` has the necessary system-level dependencies.

## GitHub & Permissions

### Permission Denied (403)
**Symptom:** `403 Forbidden` when creating branches or opening Pull Requests.
**Resolution:**
- Verify that your `GITHUB_TOKEN` has `contents: write` and `pull-requests: write` permissions.
- Ensure the repository is listed in `OPTED_IN_REPOS` and NOT in `PAUSED_REPOS`.

## Budgets & Locks

### Repository Locked
**Symptom:** "Repository is locked by another run."
**Resolution:**
- This occurs if a previous run was interrupted. Locks expire after `LOCK_TTL_SECONDS` (default 900s). 
- You can wait for the expiration or manually clear the `repository_locks` table in the state database (`data/agent_state.db` or PostgreSQL).

### Daily Budget Exhausted
**Symptom:** The agent stops creating PRs or consuming tokens.
**Resolution:**
- Check `MAX_PRS_PER_DAY` and `MAX_TOKENS_PER_DAY`. These budgets reset daily at 00:00 UTC.