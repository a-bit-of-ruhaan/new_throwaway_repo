# Daily Automation

The GitHub Actions schedule runs at `03:00 UTC`. It invokes the real `--all` scheduler, which discovers every repository in `OPTED_IN_REPOS`, rotates order fairly, acquires a repository lock, performs an inspection, and continues after isolated repository failures.

Inspection is independent of PR and change budgets. Exhausted change budgets cause implementation or publication to be deferred, not repository inspection to be skipped.

Tier 2 auto-merging is disabled by default. Tier 3 work, sensitive work, dependencies, and issue-to-code changes are Draft PRs.
