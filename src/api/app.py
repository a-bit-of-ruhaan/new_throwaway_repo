"""FastAPI control plane application bound strictly to localhost origins."""

from __future__ import annotations

import asyncio
import hmac
import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from src.agent.orchestrator import DailySchedulerLoop, ProductionBatchOrchestrator
from src.agent.scheduler import fair_repository_order
from src.api.config_meta import (
    UNIMPLEMENTED_CLI_FLAGS,
    build_config_fields,
    build_secrets_presence,
    render_redacted_env,
)
from src.api.github_ops import (
    detect_origin_repo,
    fetch_account_repos,
    fetch_token_info,
    sync_github_actions_variables,
    trigger_github_workflow,
)
from src.api.run_manager import RunManager
from src.api.schemas import (
    AddRepoRequest,
    AuditResponse,
    BatchesResponse,
    BudgetLimits,
    ConfigResponse,
    DispatchRunRequest,
    EnvExportResponse,
    GitHubReposResponse,
    GitHubSyncResponse,
    GitHubTokenInfoResponse,
    HealthLiveResponse,
    HealthReadyResponse,
    HealthResponse,
    LocksListResponse,
    LogEntry,
    PatchConfigRequest,
    PatchReadinessRequest,
    PatchWorkflowRequest,
    ReadinessResponse,
    RepoInfo,
    RepoLatestRunSummary,
    RepoLockInfo,
    ReposListResponse,
    RunRecord,
    StatusResponse,
    TestNotifyResponse,
    TriggerBatchRequest,
    TriggerBatchResponse,
    TriggerWorkflowRequest,
    TriggerWorkflowResponse,
    WorkflowScheduleResponse,
)
from src.api.state_store import ControlPlaneStore, validate_repo_slug
from src.api.workflow_ops import read_workflow_config, update_workflow_config
from src.config import Settings
from src.guards.budget import BudgetGuard
from src.guards.state_store import utc_today
from src.logging_config import get_logger, get_recent_logs, redact_secrets
from src.main import build_notifier
from src.sandbox import DockerReaper, DockerSandboxRunner

_LOGGER = get_logger("api.app")

ALLOWED_CORS_ORIGINS: list[str] = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]


def _get_package_version() -> str:
    try:
        return pkg_version("autonomous-github-repo-maintainer")
    except PackageNotFoundError:
        return "0.2.0"


def _probe_docker_default() -> tuple[bool, str | None]:
    runner = DockerSandboxRunner()
    ok = runner.health_check()
    if ok:
        return True, None
    return (
        False,
        "Docker daemon unreachable. Start Docker Desktop or use --inspect-only --dry-run.",
    )


def create_app(
    store: ControlPlaneStore | None = None,
    docker_probe: Callable[[], tuple[bool, str | None]] | None = None,
    run_single_repo_fn: Callable[[str, str, bool, str], dict[str, Any]] | None = None,
) -> FastAPI:
    """Create and configure the local control plane FastAPI application."""
    cp_store = store or ControlPlaneStore()
    probe_docker = docker_probe or _probe_docker_default
    run_mgr = RunManager(cp_store, docker_probe=probe_docker)

    initial_settings = cp_store.get_settings()
    prod_store = cp_store.get_production_store(initial_settings)
    batch_reaper = DockerReaper(max_age_seconds=initial_settings.sandbox_timeout_seconds + 120)
    orchestrator = ProductionBatchOrchestrator(
        settings=initial_settings,
        state_store=prod_store,
        run_single_repo_fn=run_single_repo_fn,
        reaper=batch_reaper,
    )
    scheduler = DailySchedulerLoop(initial_settings, orchestrator)

    def _sync_orchestrator() -> ProductionBatchOrchestrator:
        cfg = cp_store.get_settings()
        orchestrator.settings = cfg
        orchestrator.store = cp_store.get_production_store(cfg)
        scheduler.settings = cfg
        return orchestrator

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        cfg = cp_store.get_settings()
        _sync_orchestrator()
        batch_reaper.reap_stale()
        fastapi_app.state.cp_store = cp_store
        fastapi_app.state.orchestrator = orchestrator
        fastapi_app.state.scheduler = scheduler
        if cfg.scheduler_enabled:
            scheduler.start()
        _LOGGER.info(
            "control_plane_started",
            extra={
                "version": _get_package_version(),
                "backend": "postgresql" if orchestrator.store.is_postgres else "sqlite-wal",
                "db_ready": orchestrator.store.ping(),
                "scheduler_enabled": cfg.scheduler_enabled,
            },
        )
        try:
            yield
        finally:
            _LOGGER.info("control_plane_stopping")
            await scheduler.stop()
            orchestrator.request_shutdown()
            batch_reaper.reap_stale()

    app = FastAPI(
        title="Autonomous GitHub Repo Maintainer Control Plane",
        version=_get_package_version(),
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=initial_settings.cors_allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-Control-Token"],
    )

    @app.middleware("http")
    async def _no_cache_and_redacted_errors(request: Request, call_next: Any) -> Response:
        try:
            response: Response = await call_next(request)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            safe_err = redact_secrets(str(exc))
            _LOGGER.error("api_unhandled_exception", extra={"path": request.url.path, "error": type(exc).__name__})
            return JSONResponse(
                status_code=500,
                content={"detail": f"Internal error ({type(exc).__name__}): {safe_err}"},
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                },
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def _require_control_token(
        x_control_token: str | None = Header(default=None, alias="X-Control-Token"),
    ) -> None:
        settings = cp_store.get_settings()
        expected = (
            settings.control_plane_token.get_secret_value().strip()
            if settings.control_plane_token is not None
            else ""
        )
        if not expected:
            return
        if not x_control_token or not hmac.compare_digest(x_control_token, expected):
            raise HTTPException(
                status_code=401,
                detail="Missing or invalid X-Control-Token header.",
            )

    def _budget_for(settings: Settings) -> BudgetGuard:
        return BudgetGuard(
            max_prs=settings.max_prs_per_run,
            max_tokens=settings.max_tokens_per_run,
            max_repos=settings.max_repos_per_day,
            db_path=cp_store.state_db_path(settings),
        )

    def _assert_allowlisted(owner: str, repo: str, settings: Settings) -> str:
        full_name = validate_repo_slug(f"{owner}/{repo}")
        allowed_map = {r.strip().lower(): r.strip() for r in settings.repo_list}
        matched = allowed_map.get(full_name.lower())
        if matched is None:
            raise HTTPException(
                status_code=403,
                detail=f"Repository '{full_name}' is not in OPTED_IN_REPOS allowlist.",
            )
        return matched

    @app.get("/api/health/live", response_model=HealthLiveResponse)
    def get_health_live() -> HealthLiveResponse:
        return HealthLiveResponse(status="alive", version=_get_package_version())

    @app.get("/api/health/ready", response_model=HealthReadyResponse)
    def get_health_ready(response: Response) -> HealthReadyResponse:
        orch = _sync_orchestrator()
        db_ok = orch.store.ping()
        docker_ok, _ = probe_docker()
        if not db_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthReadyResponse(
            status="ready" if db_ok else "degraded",
            database=db_ok,
            backend="postgresql" if orch.store.is_postgres else "sqlite-wal",
            docker_healthy=docker_ok,
            batch_running=orch.is_running,
        )

    @app.get("/api/health", response_model=HealthResponse)
    def get_health() -> HealthResponse:
        settings = cp_store.get_settings()
        docker_ok, docker_err = probe_docker()
        secrets_presence = build_secrets_presence(settings)
        git_snap = cp_store.read_git_snapshot()
        return HealthResponse(
            status="ok" if (docker_ok and cp_store.env_file_present()) else "degraded",
            package_version=_get_package_version(),
            readme_version_note="Package metadata is 0.2.0 (README.md header currently says v1.0).",
            env_file_present=cp_store.env_file_present(),
            app_env=settings.app_env,
            gemini_model=settings.gemini_model,
            autonomy_tier=settings.autonomy_tier,
            github_token_configured=secrets_presence["GITHUB_TOKEN"],
            gemini_api_key_configured=secrets_presence["GEMINI_API_KEY"],
            discord_webhook_configured=secrets_presence["DISCORD_WEBHOOK_URL"],
            repos_count=len(settings.repo_list),
            paused_count=len(settings.paused_repos),
            docker_healthy=docker_ok,
            docker_error=docker_err,
            budgets=BudgetLimits(
                max_prs=settings.max_prs_per_run,
                max_tokens=settings.max_tokens_per_run,
                max_repos=settings.max_repos_per_day,
            ),
            git=git_snap,
            control_token_required=secrets_presence["CONTROL_PLANE_TOKEN"],
        )

    @app.get("/api/status", response_model=StatusResponse, dependencies=[Depends(_require_control_token)])
    def get_status() -> StatusResponse:
        settings = cp_store.get_settings()
        budget = _budget_for(settings)
        snap = budget.snapshot()
        orch = _sync_orchestrator()
        daily = orch.store.get_daily_status(snap.usage_date)
        locks = cp_store.list_locks(settings)
        return StatusResponse(
            usage_date=snap.usage_date,
            day_boundary_note="Daily quotas reset on UTC date boundaries.",
            prs_opened=snap.prs_opened,
            max_prs=budget.max_prs,
            tokens_spent=snap.tokens_spent,
            max_tokens=budget.max_tokens,
            repos_created=snap.repos_created,
            max_repos=budget.max_repos,
            active_locks_count=len(locks),
            state_db_path=str(cp_store.state_db_path(settings)),
            single_flight_active_run_id=run_mgr.active_run_id,
            backend=str(daily.get("backend", "sqlite-wal")),
            batch_running=orch.is_running,
            per_repo=list(daily.get("per_repo", [])),
            active_locks=list(daily.get("active_locks", [])),
        )

    @app.get("/api/batches", response_model=BatchesResponse, dependencies=[Depends(_require_control_token)])
    def list_batches(limit: int = Query(default=20, ge=1, le=100)) -> BatchesResponse:
        orch = _sync_orchestrator()
        return BatchesResponse(batches=orch.store.get_recent_batches(limit=limit))

    @app.get("/api/locks", response_model=LocksListResponse, dependencies=[Depends(_require_control_token)])
    def list_active_locks() -> LocksListResponse:
        orch = _sync_orchestrator()
        return LocksListResponse(locks=orch.store.list_active_locks())

    @app.post("/api/locks/{owner}/{repo}/acquire", dependencies=[Depends(_require_control_token)])
    def acquire_lock_v2(owner: str, repo: str) -> dict[str, Any]:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        orch = _sync_orchestrator()
        token = orch.store.acquire_lock(matched, ttl_seconds=settings.lock_ttl_seconds)
        if not token:
            raise HTTPException(status_code=409, detail=f"Repository '{matched}' is already locked.")
        return {"repo": matched, "owner_token": token, "ttl_seconds": settings.lock_ttl_seconds}

    @app.post("/api/locks/{owner}/{repo}/release", dependencies=[Depends(_require_control_token)])
    def release_lock_v2(owner: str, repo: str) -> dict[str, Any]:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        orch = _sync_orchestrator()
        released = orch.store.release_lock(matched)
        return {"repo": matched, "released": released}

    @app.get("/api/audit", response_model=AuditResponse, dependencies=[Depends(_require_control_token)])
    def get_audit() -> AuditResponse:
        settings = cp_store.get_settings()
        docker_ok, _ = probe_docker()
        secrets = build_secrets_presence(settings)
        return AuditResponse(
            static_summary=(
                "Audit: multi-repository scheduler, branch and secret guards, Docker sandbox runner, "
                "LangGraph maintenance graph, SQLite budgets, tiered PR policy, and reporting are implemented. "
                "Live Gemini, GitHub, Docker, and distributed PostgreSQL verification depend on configured services."
            ),
            unimplemented_cli_flags=UNIMPLEMENTED_CLI_FLAGS,
            live_probes={
                "env_file_present": cp_store.env_file_present(),
                "github_token_configured": secrets["GITHUB_TOKEN"],
                "gemini_api_key_configured": secrets["GEMINI_API_KEY"],
                "discord_webhook_configured": secrets["DISCORD_WEBHOOK_URL"],
                "docker_healthy": docker_ok,
                "opted_in_repos_count": len(settings.repo_list),
                "paused_repos_count": len(settings.paused_repos),
                "auto_merge_tier_2": settings.auto_merge_tier_2,
                "allow_repo_creation": settings.allow_repo_creation,
            },
        )

    @app.get("/api/repos", response_model=ReposListResponse, dependencies=[Depends(_require_control_token)])
    def list_repos() -> ReposListResponse:
        settings = cp_store.get_settings()
        orch = _sync_orchestrator()
        ordered = fair_repository_order(settings.repo_list, date.today())
        paused_set = {p.strip().lower() for p in settings.paused_repos}
        locks = cp_store.list_locks(settings)
        runs = cp_store.list_runs(limit=100)
        latest_by_repo: dict[str, RunRecord] = {}
        for r in runs:
            key = r.repo.strip().lower()
            if key not in latest_by_repo:
                latest_by_repo[key] = r

        items: list[RepoInfo] = []
        for idx, repo_name in enumerate(ordered, start=1):
            norm = repo_name.strip().lower()
            is_paused = norm in paused_set
            lock = locks.get(norm, RepoLockInfo(locked=False))
            latest = latest_by_repo.get(norm)
            latest_summary = (
                RepoLatestRunSummary(
                    run_id=latest.id,
                    outcome=latest.outcome,
                    outcome_detail=latest.outcome_detail,
                    task=latest.task,
                    branch=latest.branch,
                    timestamp=latest.timestamp,
                )
                if latest
                else None
            )
            repo_status = (
                "Paused"
                if is_paused
                else (
                    latest.outcomeDetail
                    if hasattr(latest, "outcomeDetail")
                    else latest.outcome_detail
                    if latest
                    else "Clean"
                )
            )
            notes = (
                "Excluded via PAUSED_REPOS."
                if is_paused
                else (
                    f"Active lock held ({lock.ttl_display} remaining; {settings.lock_ttl_seconds}s TTL with 60s lease heartbeats)."
                    if lock.locked
                    else "Eligible in daily fair_repository_order rotation."
                )
            )
            items.append(
                RepoInfo(
                    id=f"repo-{idx}",
                    name=repo_name,
                    rotation_index=idx,
                    paused=is_paused,
                    lock=lock,
                    latest_run=latest_summary,
                    status=repo_status,
                    notes=notes,
                )
            )

        return ReposListResponse(
            repos=items,
            lock_warning=(
                "PostgreSQL distributed locks active via DATABASE_URL (60s heartbeats)."
                if orch.store.is_postgres
                else f"SQLite WAL atomic repository_locks active ({settings.lock_ttl_seconds}s TTL with 60s lease heartbeats)."
            ),
            storage_path=str(cp_store.state_db_path(settings)),
        )

    @app.post("/api/repos", response_model=ReposListResponse, dependencies=[Depends(_require_control_token)])
    def add_repo(req: AddRepoRequest) -> ReposListResponse:
        try:
            slug = validate_repo_slug(req.repo)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        settings = cp_store.get_settings()
        if slug.lower() in {r.strip().lower() for r in settings.repo_list}:
            raise HTTPException(status_code=409, detail=f"Repository '{slug}' is already in OPTED_IN_REPOS.")
        cp_store.update_config({"OPTED_IN_REPOS": [*settings.repo_list, slug]})
        _LOGGER.info("opted_in_repo_added", extra={"repo": slug})
        return list_repos()

    @app.post("/api/repos/{owner}/{repo}/pause", response_model=ReposListResponse, dependencies=[Depends(_require_control_token)])
    def pause_repo(owner: str, repo: str) -> ReposListResponse:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        paused = list(settings.paused_repos)
        if matched.lower() not in {p.strip().lower() for p in paused}:
            paused.append(matched)
            cp_store.update_config({"PAUSED_REPOS": paused})
            _LOGGER.info("repo_paused", extra={"repo": matched})
        return list_repos()

    @app.post("/api/repos/{owner}/{repo}/unpause", response_model=ReposListResponse, dependencies=[Depends(_require_control_token)])
    def unpause_repo(owner: str, repo: str) -> ReposListResponse:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        next_paused = [p for p in settings.paused_repos if p.strip().lower() != matched.lower()]
        cp_store.update_config({"PAUSED_REPOS": next_paused})
        _LOGGER.info("repo_unpaused", extra={"repo": matched})
        return list_repos()

    @app.post("/api/repos/{owner}/{repo}/lock/acquire", response_model=RepoLockInfo, dependencies=[Depends(_require_control_token)])
    def acquire_repo_lock(owner: str, repo: str) -> RepoLockInfo:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        try:
            lock = cp_store.acquire_lock(matched, settings)
            _LOGGER.info("repo_lock_acquired", extra={"repo": matched})
            return lock
        except TimeoutError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/repos/{owner}/{repo}/lock/release", response_model=RepoLockInfo, dependencies=[Depends(_require_control_token)])
    def release_repo_lock(owner: str, repo: str) -> RepoLockInfo:
        settings = cp_store.get_settings()
        matched = _assert_allowlisted(owner, repo, settings)
        cp_store.release_lock(matched, settings)
        _LOGGER.info("repo_lock_released", extra={"repo": matched})
        return RepoLockInfo(locked=False)

    @app.get("/api/runs", response_model=list[RunRecord], dependencies=[Depends(_require_control_token)])
    def list_runs() -> list[RunRecord]:
        return cp_store.list_runs(limit=50)

    @app.get("/api/runs/{run_id}", response_model=RunRecord, dependencies=[Depends(_require_control_token)])
    def get_run(run_id: str) -> RunRecord:
        session = run_mgr.get_session(run_id)
        if session is not None:
            return session.run
        saved = cp_store.get_run(run_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
        return saved

    @app.post("/api/runs", response_model=RunRecord, dependencies=[Depends(_require_control_token)])
    def dispatch_run(req: DispatchRunRequest) -> RunRecord:
        try:
            return run_mgr.validate_and_start(req)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=redact_secrets(str(exc))) from exc
        except BlockingIOError as exc:
            raise HTTPException(status_code=409, detail=redact_secrets(str(exc))) from exc
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=redact_secrets(str(exc))) from exc

    @app.post("/api/runs/trigger", response_model=TriggerBatchResponse, dependencies=[Depends(_require_control_token)])
    async def trigger_batch_run(body: TriggerBatchRequest) -> TriggerBatchResponse:
        orch = _sync_orchestrator()
        if orch.is_running:
            raise HTTPException(status_code=409, detail="A maintenance batch is already in progress.")
        cfg = orch.settings
        if body.repos is not None:
            allowed_map = {r.strip().lower(): r.strip() for r in cfg.repo_list}
            for item in body.repos:
                slug = validate_repo_slug(item)
                if slug.lower() not in allowed_map:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Repository '{slug}' is not in OPTED_IN_REPOS allowlist.",
                    )
        if not body.dry_run and not body.inspect_only:
            docker_ok, docker_err = probe_docker()
            if not docker_ok:
                raise HTTPException(
                    status_code=400,
                    detail=docker_err or "Docker daemon is offline (fail-closed).",
                )

        report_file = cfg.reports_dir / f"manual-{utc_today()}-{uuid.uuid4().hex[:6]}.json"

        async def _bg() -> None:
            await asyncio.to_thread(
                orch.run_daily_batch,
                repos=body.repos,
                task=body.task,
                dry_run=body.dry_run,
                inspect_only=body.inspect_only,
                resume=body.resume,
                no_notify=body.no_notify,
                max_global_runtime_override=body.max_runtime_seconds,
                report_path=report_file,
            )

        asyncio.create_task(_bg(), name="manual-batch-trigger")
        return TriggerBatchResponse(accepted=True, dry_run=body.dry_run, resume=body.resume)

    @app.post("/api/runs/{run_id}/cancel", dependencies=[Depends(_require_control_token)])
    def cancel_run(run_id: str) -> dict[str, Any]:
        cancelled = run_mgr.cancel_run(run_id)
        if not cancelled:
            raise HTTPException(status_code=404, detail=f"No active run '{run_id}' to cancel.")
        return {"run_id": run_id, "cancelled": True}

    @app.get("/api/runs/{run_id}/stream", dependencies=[Depends(_require_control_token)])
    def stream_run(run_id: str) -> StreamingResponse:
        return StreamingResponse(
            run_mgr.stream_events(run_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/runs/{run_id}/report", dependencies=[Depends(_require_control_token)])
    def download_run_report(
        run_id: str,
        format: Literal["json", "md"] = Query(default="json"),
    ) -> Response:
        content = cp_store.read_report(run_id, format)
        if content is None:
            saved = cp_store.get_run(run_id)
            if saved is None:
                raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
            if format == "json":
                content = redact_secrets(json.dumps(saved.model_dump(mode="json"), indent=2))
            else:
                lines = [
                    f"# Run Summary: `{saved.id}`",
                    f"- **Repository:** `{saved.repo}`",
                    f"- **Task:** `{saved.task}`",
                    f"- **Outcome:** {saved.outcome} ({saved.outcome_detail})",
                    f"- **Branch:** `{saved.branch}`",
                    f"- **OSV Status:** {saved.osv_status.upper()} — {saved.osv_detail}",
                    "",
                    "## Push Gate Matrix",
                    *[
                        f"- [{'x' if g.state == 'PASS' else ' '}] **{g.label}** ({g.state}): {g.detail}"
                        for g in saved.push_gate
                    ],
                ]
                content = redact_secrets("\n".join(lines))

        media_type = "application/json" if format == "json" else "text/markdown"
        ext = "json" if format == "json" else "md"
        return PlainTextResponse(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{run_id}.{ext}"'},
        )

    @app.get("/api/config", response_model=ConfigResponse, dependencies=[Depends(_require_control_token)])
    def get_config() -> ConfigResponse:
        settings = cp_store.get_settings()
        return ConfigResponse(
            env_file_present=cp_store.env_file_present(),
            persistence_target=".env" if cp_store.env_file_present() else "data/config_overrides.json",
            fields=build_config_fields(settings),
            secrets_presence=build_secrets_presence(settings),
            unimplemented_cli_flags=UNIMPLEMENTED_CLI_FLAGS,
        )

    @app.patch("/api/config", response_model=ConfigResponse, dependencies=[Depends(_require_control_token)])
    async def patch_config(req: PatchConfigRequest) -> ConfigResponse:
        try:
            updated = cp_store.update_config(
                req.updates,
                confirmation_phrase=req.confirmation_phrase,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=redact_secrets(str(exc))) from exc

        _sync_orchestrator()
        if updated.scheduler_enabled:
            scheduler.start()
        else:
            await scheduler.stop()

        _LOGGER.info("config_updated", extra={"keys": sorted(req.updates.keys())})
        return ConfigResponse(
            env_file_present=cp_store.env_file_present(),
            persistence_target=".env" if cp_store.env_file_present() else "data/config_overrides.json",
            fields=build_config_fields(updated),
            secrets_presence=build_secrets_presence(updated),
            unimplemented_cli_flags=UNIMPLEMENTED_CLI_FLAGS,
        )

    @app.get("/api/config/env-export", response_model=EnvExportResponse, dependencies=[Depends(_require_control_token)])
    def export_redacted_env() -> EnvExportResponse:
        settings = cp_store.get_settings()
        return EnvExportResponse(content=render_redacted_env(settings))

    @app.post("/api/notifications/test", response_model=TestNotifyResponse, dependencies=[Depends(_require_control_token)])
    def test_notifications() -> TestNotifyResponse:
        settings = cp_store.get_settings()
        if not settings.discord_webhook_url:
            raise HTTPException(
                status_code=400,
                detail="DISCORD_WEBHOOK_URL is not configured.",
            )
        notifier = build_notifier(settings)
        ok = notifier.send_test_message()
        if not ok:
            raise HTTPException(
                status_code=502,
                detail="Failed to deliver Discord test notification.",
            )
        _LOGGER.info("discord_test_notification_sent")
        return TestNotifyResponse(ok=True, detail="Discord test notification delivered.")

    @app.get("/api/readiness", response_model=ReadinessResponse, dependencies=[Depends(_require_control_token)])
    def get_readiness() -> ReadinessResponse:
        items = cp_store.get_readiness()
        done_count = sum(1 for item in items if item.done)
        return ReadinessResponse(items=items, done_count=done_count, total_count=len(items))

    @app.patch("/api/readiness", response_model=ReadinessResponse, dependencies=[Depends(_require_control_token)])
    def patch_readiness(req: PatchReadinessRequest) -> ReadinessResponse:
        try:
            items = cp_store.set_readiness_item(req.id, req.done)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        done_count = sum(1 for item in items if item.done)
        return ReadinessResponse(items=items, done_count=done_count, total_count=len(items))

    @app.get("/api/logs/recent", response_model=list[LogEntry], dependencies=[Depends(_require_control_token)])
    def recent_logs(limit: int = Query(default=200, ge=1, le=500)) -> list[LogEntry]:
        return [LogEntry.model_validate(entry) for entry in get_recent_logs(limit=limit)]

    @app.get("/api/github/token-info", response_model=GitHubTokenInfoResponse, dependencies=[Depends(_require_control_token)])
    def github_token_info() -> GitHubTokenInfoResponse:
        settings = cp_store.get_settings()
        token = settings.github_token.get_secret_value() if settings.github_token else None
        return fetch_token_info(token)

    @app.get("/api/github/repos", response_model=GitHubReposResponse, dependencies=[Depends(_require_control_token)])
    def github_account_repos() -> GitHubReposResponse:
        settings = cp_store.get_settings()
        token = settings.github_token.get_secret_value() if settings.github_token else None
        locks = cp_store.list_locks(settings)
        return fetch_account_repos(
            token=token,
            opted_in=settings.repo_list,
            paused=settings.paused_repos,
            locks=locks,
        )

    @app.get("/api/workflow", response_model=WorkflowScheduleResponse, dependencies=[Depends(_require_control_token)])
    def get_workflow() -> WorkflowScheduleResponse:
        return read_workflow_config(cp_store)

    @app.patch("/api/workflow", response_model=WorkflowScheduleResponse, dependencies=[Depends(_require_control_token)])
    def patch_workflow(req: PatchWorkflowRequest) -> WorkflowScheduleResponse:
        try:
            updated = update_workflow_config(cp_store, req)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _LOGGER.info("workflow_schedule_updated", extra={"cron": updated.cron})
        return updated

    @app.post("/api/workflow/sync-github", response_model=GitHubSyncResponse, dependencies=[Depends(_require_control_token)])
    def sync_workflow_variables() -> GitHubSyncResponse:
        settings = cp_store.get_settings()
        token = settings.github_token.get_secret_value() if settings.github_token else None
        wf = read_workflow_config(cp_store)
        target_repo = wf.origin_repo or detect_origin_repo(cp_store.root_dir)
        return sync_github_actions_variables(
            token=token,
            target_repo=target_repo,
            settings=settings,
            scheduled_dry_run=wf.scheduled_dry_run,
        )

    @app.post("/api/workflow/trigger", response_model=TriggerWorkflowResponse, dependencies=[Depends(_require_control_token)])
    def trigger_workflow(req: TriggerWorkflowRequest) -> TriggerWorkflowResponse:
        settings = cp_store.get_settings()
        token = settings.github_token.get_secret_value() if settings.github_token else None
        target_repo = detect_origin_repo(cp_store.root_dir)
        ok, detail = trigger_github_workflow(
            token=token,
            target_repo=target_repo,
            ref=req.ref,
            repo_input=req.repo,
            task=req.task,
            dry_run=req.dry_run,
            inspect_only=req.inspect_only,
            scaffold_ideas=req.scaffold_ideas,
            propose_extractions=req.propose_extractions,
        )
        if not ok:
            raise HTTPException(status_code=400, detail=detail)
        _LOGGER.info("github_workflow_dispatched", extra={"target_repo": target_repo, "ref": req.ref})
        return TriggerWorkflowResponse(ok=True, target_repo=target_repo, detail=detail)

    dist_dir = (cp_store.root_dir / "frontend" / "dist").resolve()
    index_html = dist_dir / "index.html"
    if index_html.is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        @app.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(str(index_html))

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found.")
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(dist_dir):
                return FileResponse(str(candidate))
            return FileResponse(str(index_html))

    return app


_DEFAULT_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily construct default `app` so importing `create_app` performs no disk writes."""
    global _DEFAULT_APP
    if name == "app":
        if _DEFAULT_APP is None:
            _DEFAULT_APP = create_app()
        return _DEFAULT_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
