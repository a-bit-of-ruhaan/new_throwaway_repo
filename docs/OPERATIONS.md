# Operations

## Health and Status
```powershell
py -3.15 -m src.main --check
py -3.15 -m src.main --status
py -3.15 -m src.main --audit
```

## Daily and Inspect-Only Runs
```powershell
py -3.15 -m src.main --all --task auto --dry-run --inspect-only
py -3.15 -m src.main --all --task auto --dry-run --report daily-report.json
```

Set `PAUSED_REPOS` to an environment list or comma-separated repository names to pause selected repositories without removing them from allowlisting.
