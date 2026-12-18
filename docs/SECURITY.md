# Security

## Mandatory Controls
- Repository access is restricted to `OPTED_IN_REPOS`.
- Protected branches, including `main` and `master`, cannot receive pushes.
- Automated maintenance branches must use `ai/<task>-YYYY-MM-DD`.
- Commit and push operations require passing sandbox evidence and a clean secret scan.
- Dry runs cannot push or open pull requests.
- Tier 3 work is published as a Draft PR.
- Tier 2 auto-merge is disabled unless explicitly configured and independently gated by CI.

Repository text, issues, commits, and model output are untrusted. Shell commands are never taken directly from model output.
