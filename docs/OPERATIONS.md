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

## Local Control Plane UI (`src/api/` + `frontend/`)

1. **Install optional API dependencies**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
```

2. **Install frontend dependencies** (use `npm.cmd` in Windows PowerShell if `npm.ps1` execution policy is restricted)

```powershell
Push-Location frontend
npm.cmd install
Pop-Location
```

3. **Start the localhost-only FastAPI backend (`127.0.0.1:8000`)**

```powershell
.\.venv\Scripts\python.exe -m src.api
```

4. **Start the Vite + React dev server (`127.0.0.1:5173`) in a second terminal**

```powershell
Push-Location frontend
npm.cmd run dev
Pop-Location
```

Open `http://127.0.0.1:5173`. See [CONTROL_PLANE_API.md](CONTROL_PLANE_API.md) for API endpoints, SSE streams, and intentional gaps.
