# Architecture

The system is organized into centralized configuration, safety guards, sandbox execution, GitHub tools, LangGraph orchestration, scaffolding, and reporting modules.

## Daily Flow
1. Discover and fair-rotate all opted-in repositories.
2. Acquire a repository lock.
3. Inspect remote metadata, recent commits, issues, source inventory, dependencies, and tests.
4. Plan a bounded, safe task.
5. Create an `ai/<task>-YYYY-MM-DD` branch.
6. Generate controlled edits.
7. Run a network-disabled Docker verification suite.
8. Scan the final diff and changed files for secrets.
9. Classify the final diff and publish according to the tier policy.
10. Persist and report the outcome, then continue to the next repository.
