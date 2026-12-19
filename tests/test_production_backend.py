"""Offline deterministic tests for the upgraded production backend modules."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from src.agent.orchestrator import DailySchedulerLoop, ProductionBatchOrchestrator
from src.agent.resilience import (
    InfrastructureCircuitBreaker,
    WorkspaceHealer,
    is_infra_exception,
    retry_with_backoff,
)
from src.api.app import create_app
from src.api.state_store import ControlPlaneStore
from src.config import Settings
from src.github_tools.preflight import check_repo_permissions
from src.guards.repository_lock import repository_lock
from src.guards.state_store import ProductionStateStore
from src.logging_config import configure_logging, get_logger
from src.sandbox.reaper import DockerReaper, MANAGED_LABEL_KEY, MANAGED_LABEL_VAL


def test_state_store_atomic_locks_renew_and_expiration(tmp_path: Path) -> None:
    """Locks must prevent double-acquisition, support heartbeat renewal, and allow expired takeover."""
    db_path = tmp_path / "state.db"
    store = ProductionStateStore(db_path=db_path)
    assert store.ping() is True
    assert store.is_postgres is False

    t1 = store.acquire_lock("acme/demo", owner_token="worker-a", ttl_seconds=60)
    assert t1 == "worker-a"

    # Competing worker cannot steal an active lock
    assert store.acquire_lock("acme/demo", owner_token="worker-b", ttl_seconds=60) is None

    # Wrong owner cannot renew or release
    assert store.renew_lock("acme/demo", owner_token="worker-b", ttl_seconds=60) is False
    assert store.release_lock("acme/demo", owner_token="worker-b") is False

    # Right owner can renew and list
    assert store.renew_lock("acme/demo", owner_token="worker-a", ttl_seconds=120) is True
    active = store.list_active_locks()
    assert len(active) == 1
    assert active[0]["owner_token"] == "worker-a"
    assert active[0]["heartbeat_at"] > 0

    # Force expiration in SQLite and verify atomic takeover by worker-b
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE repository_locks SET expires_at = ? WHERE repo_full_name = ?",
            (time.time() - 5.0, "acme/demo"),
        )
        conn.commit()

    t2 = store.acquire_lock("acme/demo", owner_token="worker-b", ttl_seconds=60)
    assert t2 == "worker-b"
    assert store.release_lock("acme/demo", owner_token="worker-b") is True
    assert store.list_active_locks() == []


def test_repository_lock_context_manager_atomic_contention(tmp_path: Path) -> None:
    """RepositoryLock must reject concurrent acquisitions and support renewal."""
    db_path = tmp_path / "locks.db"
    with repository_lock(db_path, "acme/demo", ttl_seconds=120) as lock:
        assert lock.renew(180) is True
        with pytest.raises(TimeoutError):
            with repository_lock(db_path, "acme/demo", ttl_seconds=120):
                pass
    # Released cleanly after exit
    with repository_lock(db_path, "acme/demo", ttl_seconds=120):
        pass


def test_state_store_quotas_and_durable_checkpoints(tmp_path: Path) -> None:
    """StateStore enforces global & per-repo daily quotas and redacts checkpoint errors."""
    store = ProductionStateStore(db_path=tmp_path / "quotas.db")
    store.start_batch("batch-1", {"task": "auto"})

    q0 = store.check_quotas("acme/a", 3, 10_000, 1, 2)
    assert q0.allowed is True

    store.record_usage("acme/a", tokens_delta=400, tasks_evaluated_delta=1, tasks_implemented_delta=1, prs_opened_delta=1)
    q_repo_pr = store.check_quotas("acme/a", 3, 10_000, 1, 2)
    assert q_repo_pr.allowed is False
    assert "Per-repo daily PR limit" in q_repo_pr.reason

    # Another repo still allowed under global PR cap (1/3)
    q_other = store.check_quotas("acme/b", 3, 10_000, 1, 2)
    assert q_other.allowed is True

    # Checkpoints redact secrets and track terminal completion
    store.save_checkpoint(
        "batch-1",
        "acme/a",
        "pr_opened",
        last_step="publish_pr",
        pr_url="https://github.com/acme/a/pull/1",
        error_summary="leaked ghp_1234567890abcdefghij1234567890",
    )
    completed = store.get_completed_repos_today()
    assert completed == {"acme/a"}
    store.finish_batch("batch-1", "completed")
    batches = store.get_recent_batches(limit=5)
    assert len(batches) == 1
    assert batches[0]["status"] == "completed"


def test_resilience_retry_circuit_breaker_and_workspace_healer(tmp_path: Path) -> None:
    """Retry respects Retry-After, circuit breaker trips at threshold, healer removes stale index.lock."""
    sleeps: list[float] = []
    attempts = 0

    class _RateLimitedError(OSError):
        headers = {"Retry-After": "3"}

    def _flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise _RateLimitedError("rate limited")
        return "ok"

    assert retry_with_backoff(_flaky, max_attempts=4, sleep_fn=sleeps.append) == "ok"
    assert sleeps == [3.0, 3.0]

    breaker = InfrastructureCircuitBreaker(failure_threshold=2)
    assert breaker.is_open is False
    breaker.record_infra_failure("first")
    assert breaker.is_open is False
    breaker.record_success()
    breaker.record_infra_failure("second")
    breaker.record_infra_failure("third")
    assert breaker.is_open is True
    assert is_infra_exception(RuntimeError("DockerUnavailableError: down")) is True

    # WorkspaceHealer removes stale index.lock and purges non-git corrupt directory
    healer = WorkspaceHealer(tmp_path / "ws", stale_lock_seconds=10)
    corrupt = healer.repo_dir("acme/broken")
    git_dir = corrupt / ".git"
    git_dir.mkdir(parents=True)
    lock_file = git_dir / "index.lock"
    lock_file.write_text("locked", encoding="utf-8")
    old_ts = time.time() - 600
    os.utime(lock_file, (old_ts, old_ts))

    healer.ensure_healthy("acme/broken")
    assert not corrupt.exists()


def test_docker_reaper_sweeps_stale_and_run_containers() -> None:
    """DockerReaper removes containers older than max_age or matching run-id."""
    c_old = MagicMock(short_id="old1", labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VAL, "started-at": str(time.time() - 5000)})
    c_fresh = MagicMock(short_id="new1", labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VAL, "started-at": str(time.time())})

    client = MagicMock()
    client.ping.return_value = True
    client.containers.list.return_value = [c_old, c_fresh]

    reaper = DockerReaper(max_age_seconds=300, docker_client=client)
    assert reaper.is_healthy() is True
    assert reaper.reap_stale() == 1
    c_old.remove.assert_called_once_with(force=True)
    c_fresh.remove.assert_not_called()

    c_run = MagicMock(short_id="run1", labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VAL, "run-id": "r-99"})
    client.containers.list.return_value = [c_run]
    assert reaper.reap_for_run("r-99") == 1
    c_run.remove.assert_called_once_with(force=True)


def test_github_preflight_permissions_checks() -> None:
    """Preflight blocks archived, pull-less, and push-less tokens in live mode."""
    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/archived":
            return httpx.Response(200, json={"archived": True, "permissions": {"pull": True, "push": True}})
        if path == "/repos/acme/readonly":
            return httpx.Response(200, json={"archived": False, "permissions": {"pull": True, "push": False}})
        if path == "/repos/acme/writable":
            return httpx.Response(200, json={"archived": False, "permissions": {"pull": True, "push": True}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(_handler))

    ok_arch, reason_arch = check_repo_permissions("acme/archived", "tok", dry_run=False, http_client=http)
    assert ok_arch is False and "archived" in reason_arch

    ok_ro_live, reason_ro = check_repo_permissions("acme/readonly", "tok", dry_run=False, http_client=http)
    assert ok_ro_live is False and "push permission" in reason_ro

    ok_ro_dry, _ = check_repo_permissions("acme/readonly", "tok", dry_run=True, http_client=http)
    assert ok_ro_dry is True

    ok_rw, _ = check_repo_permissions("acme/writable", "tok", dry_run=False, http_client=http)
    assert ok_rw is True


def test_orchestrator_resume_isolation_circuit_breaker_and_report(tmp_path: Path) -> None:
    """Orchestrator skips completed checkpoints, isolates faults, writes reports, and trips breaker."""
    settings = Settings(
        _env_file=None,
        github_token="ghp_test_token_1234567890abcdef123456",
        gemini_api_key="AIzaSyDummyKeyValue123456789012345",
        github_opted_in_repos=["acme/one", "acme/two", "acme/paused"],
        paused_repos=["acme/paused"],
        workspace_dir=tmp_path / "ws",
        state_db_path=tmp_path / "state.db",
        reports_dir=tmp_path / "reports",
    )
    store = ProductionStateStore(db_path=tmp_path / "state.db")
    reaper = MagicMock(spec=DockerReaper)
    reaper.is_healthy.return_value = True
    reaper.reap_stale.return_value = 0
    reaper.reap_for_run.return_value = 0

    calls: list[str] = []

    def _runner(repo: str, _task: str, _dry_run: bool, _run_id: str) -> dict[str, Any]:
        calls.append(repo)
        if repo == "acme/one":
            return {"status": "dry_run_passed", "tokens_used": 120}
        return {"status": "no_action", "tokens_used": 10}

    orch = ProductionBatchOrchestrator(
        settings=settings,
        state_store=store,
        run_single_repo_fn=_runner,
        preflight_fn=lambda _r, _t, _d: (True, "ok"),
        reaper=reaper,
    )
    report_file = tmp_path / "reports" / "batch.json"
    summary1 = orch.run_daily_batch(dry_run=True, resume=True, no_notify=True, report_path=report_file)
    assert summary1.status == "completed"
    assert set(calls) == {"acme/one", "acme/two"}
    assert report_file.is_file()
    report_data = json.loads(report_file.read_text(encoding="utf-8"))
    assert report_data["batch_id"] == summary1.batch_id

    # Second run with resume=True skips already completed repos
    calls.clear()
    summary2 = orch.run_daily_batch(dry_run=True, resume=True, no_notify=True)
    assert calls == []
    statuses = {o.repo_full_name: o.status for o in summary2.outcomes}
    assert statuses["acme/one"] == "skipped_already_completed"
    assert statuses["acme/two"] == "skipped_already_completed"
    assert statuses["acme/paused"] == "skipped_paused"

    # Circuit breaker trips after 3 consecutive infra failures
    settings_cb = Settings(
        _env_file=None,
        github_token="ghp_test_token_1234567890abcdef123456",
        gemini_api_key="AIzaSyDummyKeyValue123456789012345",
        github_opted_in_repos=["acme/r1", "acme/r2", "acme/r3", "acme/r4"],
        workspace_dir=tmp_path / "ws2",
        state_db_path=tmp_path / "state_cb.db",
    )
    store_cb = ProductionStateStore(db_path=tmp_path / "state_cb.db")

    def _infra_fail(_repo: str, _task: str, _dry_run: bool, _run_id: str) -> dict[str, Any]:
        raise RuntimeError("ResourceExhausted: all gemini api keys exhausted")

    orch_cb = ProductionBatchOrchestrator(
        settings=settings_cb,
        state_store=store_cb,
        run_single_repo_fn=_infra_fail,
        preflight_fn=lambda _r, _t, _d: (True, "ok"),
        reaper=reaper,
    )
    summary_cb = orch_cb.run_daily_batch(dry_run=True, resume=False, no_notify=True)
    assert summary_cb.status == "completed_with_stop"
    assert "Circuit breaker opened" in (summary_cb.stopped_reason or "")
    assert len(summary_cb.outcomes) == 3  # 4th repo skipped cleanly


def test_daily_scheduler_loop_duplicate_day_protection(tmp_path: Path) -> None:
    """DailySchedulerLoop triggers once per matching UTC day/minute."""
    settings = Settings(
        _env_file=None,
        scheduler_enabled=True,
        scheduler_utc_hour=4,
        scheduler_utc_minute=15,
        scheduled_dry_run=True,
        reports_dir=tmp_path / "reports",
        state_db_path=tmp_path / "sched.db",
    )
    store = ProductionStateStore(db_path=tmp_path / "sched.db")
    reaper = MagicMock(spec=DockerReaper)
    reaper.is_healthy.return_value = True
    reaper.reap_stale.return_value = 0
    orch = ProductionBatchOrchestrator(settings=settings, state_store=store, reaper=reaper)
    loop = DailySchedulerLoop(settings, orch)

    wrong_time = datetime(2026, 12, 18, 4, 14, tzinfo=timezone.utc)
    match_time = datetime(2026, 12, 18, 4, 15, tzinfo=timezone.utc)

    assert asyncio.run(loop.tick_once(wrong_time)) is False
    assert asyncio.run(loop.tick_once(match_time)) is True
    # Duplicate tick in the same minute/day is suppressed
    assert asyncio.run(loop.tick_once(match_time)) is False

    # Catch-up triggers when starting after scheduled UTC minute on a fresh day
    store_catchup = ProductionStateStore(db_path=tmp_path / "sched_catchup.db")
    orch_catchup = ProductionBatchOrchestrator(settings=settings, state_store=store_catchup, reaper=reaper)
    loop_catchup = DailySchedulerLoop(settings, orch_catchup)
    now_utc = datetime.now(timezone.utc)
    late_settings = settings.model_copy(
        update={
            "scheduler_utc_hour": max(0, now_utc.hour - 1) if now_utc.hour > 0 else 0,
            "scheduler_utc_minute": 0,
        }
    )
    loop_catchup.settings = late_settings
    assert asyncio.run(loop_catchup.tick_once(now_utc)) is True
    # Restarting on the same UTC day must NOT double-run because batch_runs persisted trigger='scheduler'
    restarted_loop = DailySchedulerLoop(late_settings, orch_catchup)
    assert asyncio.run(restarted_loop.tick_once(now_utc)) is False


def test_production_api_endpoints_and_cli_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify /api/health/live, /api/health/ready, /api/batches, /api/locks, /api/runs/trigger, and CLI."""
    monkeypatch.delenv("CONTROL_PLANE_TOKEN", raising=False)
    root = tmp_path / "app_root"
    root.mkdir(parents=True, exist_ok=True)
    env_path = root / ".env"
    env_path.write_text(
        "OPTED_IN_REPOS=acme/demo\n"
        "GITHUB_TOKEN=ghp_test_token_1234567890abcdef123456\n"
        "GEMINI_API_KEY=AIzaSyDummyKeyValue123456789012345\n",
        encoding="utf-8",
    )
    cp_store = ControlPlaneStore(root_dir=root, data_dir=root / "data", env_path=env_path)
    app = create_app(
        store=cp_store,
        docker_probe=lambda: (True, None),
        run_single_repo_fn=lambda repo, _t, _d, _rid: {"status": "dry_run_passed", "tokens_used": 42},
    )

    with TestClient(app) as client:
        live = client.get("/api/health/live")
        assert live.status_code == 200
        assert live.json()["status"] == "alive"

        ready = client.get("/api/health/ready")
        assert ready.status_code == 200
        assert ready.json()["database"] is True
        assert ready.json()["backend"] == "sqlite-wal"

        acq = client.post("/api/locks/acme/demo/acquire")
        assert acq.status_code == 200
        assert acq.json()["repo"] == "acme/demo"

        locks = client.get("/api/locks")
        assert locks.status_code == 200
        assert len(locks.json()["locks"]) == 1

        # Second acquire returns 409
        assert client.post("/api/locks/acme/demo/acquire").status_code == 409

        rel = client.post("/api/locks/acme/demo/release")
        assert rel.status_code == 200
        assert rel.json()["released"] is True

        batches = client.get("/api/batches")
        assert batches.status_code == 200
        assert "batches" in batches.json()

        trig = client.post("/api/runs/trigger", json={"dry_run": True, "resume": True})
        assert trig.status_code == 200
        assert trig.json()["accepted"] is True

        # Updating scheduler config via PATCH /api/config must live-sync the running scheduler
        patched = client.patch("/api/config", json={"updates": {"SCHEDULER_UTC_HOUR": 9, "SCHEDULER_ENABLED": True}})
        assert patched.status_code == 200
        assert app.state.scheduler.settings.scheduler_utc_hour == 9
        assert app.state.scheduler.settings.scheduler_enabled is True
        assert app.state.scheduler._task is not None
        disabled = client.patch("/api/config", json={"updates": {"SCHEDULER_ENABLED": False}})
        assert disabled.status_code == 200
        assert app.state.scheduler._task is None

    # Verify configure_logging("DEBUG") dynamically updates logger level (--verbose)
    configure_logging("DEBUG")
    assert logging.getLogger("maintainer").level == logging.DEBUG
    assert get_logger("test.verbose").getEffectiveLevel() == logging.DEBUG
    configure_logging("INFO")

    # Verify src.production_backend --check and --status
    from src.production_backend import main as prod_main

    monkeypatch.setenv("STATE_DB_PATH", str(tmp_path / "cli_state.db"))
    assert prod_main(["--check"]) == 0
    assert prod_main(["--status"]) == 0
    # Non-localhost --serve without CONTROL_PLANE_TOKEN must fail closed
    assert prod_main(["--serve", "--host", "0.0.0.0"]) == 1


def test_bounded_ci_polling_concurrency_and_spa_serving(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify bounded CI monitor polling, concurrent batch execution, SPA serving, and security headers."""
    from types import SimpleNamespace
    from src.github_tools.client import GitHubClient
    from src.github_tools.models import AutonomyTier
    from src.guards.budget import BudgetGuard

    # 1. Bounded CI polling in try_auto_merge_pr
    gh = MagicMock()
    repo = MagicMock()
    gh.get_repo.return_value = repo
    pr = MagicMock(draft=False, merged=False, state="open", head=SimpleNamespace(sha="abc"))
    pr.merge.return_value = SimpleNamespace(merged=True)
    repo.get_pull.return_value = pr
    commit = MagicMock()
    repo.get_commit.return_value = commit
    commit.get_combined_status.return_value = SimpleNamespace(state="pending", total_count=0)

    polls = {"count": 0}

    def _check_runs() -> list[Any]:
        polls["count"] += 1
        if polls["count"] < 3:
            return [SimpleNamespace(name="ci", status="in_progress", conclusion=None)]
        return [SimpleNamespace(name="ci", status="completed", conclusion="success")]

    commit.get_check_runs.side_effect = _check_runs
    clock_val = {"t": 0.0}

    def _fake_sleep(sec: float) -> None:
        clock_val["t"] += sec

    client_gh = GitHubClient(
        github_token="ghp_test_token_1234567890abcdef123456",
        allowed_repos=["acme/demo"],
        budget_guard=BudgetGuard(),
        github_instance=gh,
    )
    merge_res = client_gh.try_auto_merge_pr(
        "acme/demo",
        10,
        AutonomyTier.TIER_2_AUTO_MERGE,
        auto_merge_enabled=True,
        max_ci_monitor_seconds=60,
        poll_interval_seconds=5.0,
        sleep_fn=_fake_sleep,
        time_fn=lambda: clock_val["t"],
    )
    assert merge_res.merged is True
    assert polls["count"] == 3

    # 2. Evaluated task quota cap in ProductionStateStore
    store = ProductionStateStore(db_path=tmp_path / "eval_cap.db")
    store.record_usage("acme/demo", tasks_evaluated_delta=2)
    q = store.check_quotas("acme/demo", 3, 100_000, 2, 3, max_tasks_evaluated_per_repo=2)
    assert q.allowed is False
    assert "evaluated task limit" in q.reason

    # 3. Concurrent batch execution (max_concurrent_repositories=2)
    settings_conc = Settings(
        _env_file=None,
        github_token="ghp_test_token_1234567890abcdef123456",
        gemini_api_key="AIzaSyDummyKeyValue123456789012345",
        github_opted_in_repos=["acme/r1", "acme/r2", "acme/r3"],
        max_concurrent_repositories=2,
        workspace_dir=tmp_path / "ws_conc",
        state_db_path=tmp_path / "conc.db",
    )
    reaper = MagicMock(spec=DockerReaper)
    reaper.is_healthy.return_value = True
    reaper.reap_stale.return_value = 0
    orch = ProductionBatchOrchestrator(
        settings=settings_conc,
        state_store=ProductionStateStore(db_path=tmp_path / "conc.db"),
        run_single_repo_fn=lambda r, _t, _d, _id: {"status": "dry_run_passed", "tokens_used": 10},
        preflight_fn=lambda _r, _t, _d: (True, "ok"),
        reaper=reaper,
    )
    conc_summary = orch.run_daily_batch(dry_run=True, resume=False, no_notify=True)
    assert conc_summary.status == "completed"
    assert len(conc_summary.outcomes) == 3

    # 4. SPA static serving + security headers + 404 on unknown /api/ path
    monkeypatch.delenv("CONTROL_PLANE_TOKEN", raising=False)
    web_root = tmp_path / "web_root"
    dist = web_root / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>Control Plane UI</body></html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (web_root / ".env").write_text("OPTED_IN_REPOS=acme/demo\n", encoding="utf-8")

    app = create_app(
        store=ControlPlaneStore(root_dir=web_root, data_dir=web_root / "data", env_path=web_root / ".env"),
        docker_probe=lambda: (True, None),
    )
    with TestClient(app) as tc:
        root_res = tc.get("/")
        assert root_res.status_code == 200
        assert "Control Plane UI" in root_res.text
        assert root_res.headers.get("x-content-type-options") == "nosniff"
        assert root_res.headers.get("x-frame-options") == "DENY"

        api_404 = tc.get("/api/does-not-exist")
        assert api_404.status_code == 404


def test_importing_api_and_facade_has_no_disk_side_effects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Importing src.api.app and src.production_backend must not create data/agent_state.db at import time."""
    import importlib
    import src.api
    import src.api.app
    import src.production_backend

    empty_ro_root = tmp_path / "empty_cwd"
    empty_ro_root.mkdir()
    monkeypatch.chdir(empty_ro_root)
    monkeypatch.delenv("STATE_DB_PATH", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    importlib.reload(src.api.app)
    importlib.reload(src.api)
    importlib.reload(src.production_backend)
    assert not (empty_ro_root / "data").exists()

