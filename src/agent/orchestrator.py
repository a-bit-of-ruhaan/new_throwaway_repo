"""Crash-proof daily batch orchestrator and built-in async UTC scheduler."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import signal
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.agent.resilience import (
    InfrastructureCircuitBreaker,
    WorkspaceHealer,
    is_infra_exception,
)
from src.agent.scheduler import fair_repository_order
from src.config import Settings
from src.github_tools.preflight import check_repo_permissions
from src.guards.state_store import ProductionStateStore, utc_today
from src.logging_config import get_logger, redact_secrets
from src.notifications.discord import DiscordNotifier
from src.sandbox.reaper import DockerReaper

_LOGGER = get_logger("agent.orchestrator")


@dataclass
class RepoExecutionOutcome:
    """Outcome summary for a single repository executed inside a batch."""

    repo_full_name: str
    status: str
    duration_seconds: float
    pr_url: str | None = None
    pr_number: int | None = None
    draft: bool | None = None
    task_category: str | None = None
    branch_name: str | None = None
    tokens_used: int = 0
    error: str | None = None


@dataclass
class BatchSummary:
    """Summary of an entire multi-repository batch execution."""

    batch_id: str
    status: str
    started_at: float
    finished_at: float = 0.0
    outcomes: list[RepoExecutionOutcome] = field(default_factory=list)
    stopped_reason: str | None = None


def _default_repo_runner_factory(
    settings: Settings,
    *,
    inspect_only: bool = False,
) -> Callable[[str, str, bool, str], dict[str, Any]]:
    """Bridge to the existing LangGraph maintenance pipeline without duplicating nodes."""

    def _run_repo(repo: str, task: str, dry_run: bool, run_id: str) -> dict[str, Any]:
        from src.agent.graph import run_repo_maintenance
        from src.main import build_dependencies

        eff_settings = settings
        if inspect_only and not eff_settings.gemini_api_keys:
            eff_settings = eff_settings.model_copy(
                update={"gemini_api_key": "inspect-only-unused"}  # type: ignore[arg-type]
            )
        deps = build_dependencies(eff_settings)
        try:
            summary = run_repo_maintenance(
                deps=deps,
                repo_full_name=repo,
                requested_task=task,  # type: ignore[arg-type]
                dry_run=dry_run,
                inspect_only=inspect_only,
                run_id=run_id,
            )
            payload = summary.model_dump()
            payload["_global_recorded"] = True
            return payload
        finally:
            deps.github_client.close()

    return _run_repo


class ProductionBatchOrchestrator:
    """Crash-proof daily batch engine with deadlines, atomic locks, heartbeats, and --resume."""

    def __init__(
        self,
        *,
        settings: Settings,
        state_store: ProductionStateStore,
        run_single_repo_fn: Callable[[str, str, bool, str], dict[str, Any]] | None = None,
        preflight_fn: Callable[[str, str | None, bool], tuple[bool, str]] | None = None,
        reaper: DockerReaper | None = None,
        healer: WorkspaceHealer | None = None,
        notifier: DiscordNotifier | None = None,
        heartbeat_interval_seconds: float = 60.0,
    ) -> None:
        self.settings: Settings = settings
        self.store: ProductionStateStore = state_store
        self.run_single_repo_fn = run_single_repo_fn
        self.preflight_fn = preflight_fn or (
            lambda repo, tok, dry: check_repo_permissions(repo, tok, dry_run=dry)
        )
        self.healer: WorkspaceHealer = healer or WorkspaceHealer(settings.workspace_dir)
        self.reaper: DockerReaper = reaper or DockerReaper(
            max_age_seconds=settings.sandbox_timeout_seconds + 120
        )
        self.notifier: DiscordNotifier = notifier or DiscordNotifier(
            webhook_url=settings.discord_webhook_url,
            timeout_seconds=settings.notification_timeout_seconds,
            notify_on_no_action=settings.notify_on_no_action,
        )
        self.heartbeat_interval_seconds: float = heartbeat_interval_seconds
        self._shutdown_event = threading.Event()
        self._active_lock = threading.Lock()
        self._is_running = False

    @property
    def is_running(self) -> bool:
        """Return True while a batch is actively executing."""
        return self._is_running

    def request_shutdown(self) -> None:
        """Signal cooperative graceful shutdown after the current step."""
        self._shutdown_event.set()

    def _install_signal_handlers(self) -> dict[int, Any]:
        previous: dict[int, Any] = {}
        if threading.current_thread() is not threading.main_thread():
            return previous

        def _handle(signum: int, _frame: Any) -> None:
            _LOGGER.warning("batch_signal_received", extra={"signal": signum})
            self._shutdown_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                previous[sig] = signal.getsignal(sig)
                signal.signal(sig, _handle)
            except (ValueError, OSError):
                pass
        return previous

    @staticmethod
    def _restore_signal_handlers(previous: dict[int, Any]) -> None:
        for sig, handler in previous.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass

    def _start_heartbeat(
        self,
        repo_full_name: str,
        owner_token: str,
        stop_evt: threading.Event,
    ) -> threading.Thread:
        def _loop() -> None:
            while not stop_evt.wait(self.heartbeat_interval_seconds):
                ok = self.store.renew_lock(
                    repo_full_name,
                    owner_token,
                    ttl_seconds=self.settings.lock_ttl_seconds,
                )
                if not ok:
                    _LOGGER.error(
                        "lock_heartbeat_lost",
                        extra={"repo": repo_full_name},
                    )
                    break

        t = threading.Thread(
            target=_loop,
            name=f"lock-hb-{repo_full_name.replace('/', '_')}",
            daemon=True,
        )
        t.start()
        return t

    def run_daily_batch(
        self,
        *,
        repos: list[str] | None = None,
        task: str = "auto",
        dry_run: bool = False,
        inspect_only: bool = False,
        resume: bool = True,
        no_notify: bool = False,
        max_global_runtime_override: int | None = None,
        report_path: Path | None = None,
        trigger: str = "manual",
    ) -> BatchSummary:
        """Execute a crash-proof maintenance batch across opted-in repositories."""
        if not self._active_lock.acquire(blocking=False):
            raise RuntimeError("A maintenance batch is already running (single-flight guard).")

        self._is_running = True
        self._shutdown_event.clear()
        target_repos = repos if repos is not None else list(self.settings.repo_list)
        batch_id = f"batch-{uuid.uuid4().hex[:12]}"
        started_at = time.time()
        global_limit = max_global_runtime_override or self.settings.max_global_runtime_seconds
        global_deadline = time.monotonic() + float(global_limit)
        summary = BatchSummary(batch_id=batch_id, status="running", started_at=started_at)
        breaker = InfrastructureCircuitBreaker(failure_threshold=3)

        runner_fn = self.run_single_repo_fn or _default_repo_runner_factory(
            self.settings,
            inspect_only=inspect_only,
        )

        prev_signals = self._install_signal_handlers()
        self.store.start_batch(
            batch_id,
            {
                "repos": target_repos,
                "task": task,
                "dry_run": dry_run,
                "inspect_only": inspect_only,
                "resume": resume,
                "trigger": trigger,
            },
        )

        try:
            self.reaper.reap_stale()
            if not dry_run and not inspect_only and not self.reaper.is_healthy():
                raise RuntimeError(
                    "DockerUnavailableError: Docker daemon is offline (fail-closed policy)."
                )

            paused = {p.strip().lower() for p in self.settings.paused_repos}
            completed_today = self.store.get_completed_repos_today() if resume else set()
            ordered_repos = fair_repository_order(target_repos)
            max_workers = max(1, int(self.settings.max_concurrent_repositories))

            pending_repos: list[str] = []
            for repo in ordered_repos:
                if repo.strip().lower() in paused:
                    summary.outcomes.append(RepoExecutionOutcome(repo, "skipped_paused", 0.0))
                    continue
                if resume and repo in completed_today:
                    _LOGGER.info("batch_skip_completed_checkpoint", extra={"repo": repo})
                    summary.outcomes.append(
                        RepoExecutionOutcome(repo, "skipped_already_completed", 0.0)
                    )
                    continue
                pending_repos.append(repo)

            if max_workers == 1:
                for repo in pending_repos:
                    if self._shutdown_event.is_set():
                        summary.stopped_reason = "graceful_shutdown_signal"
                        break

                    remaining_global = global_deadline - time.monotonic()
                    if remaining_global < 45.0:
                        summary.stopped_reason = f"global_runtime_budget_exhausted ({global_limit}s)"
                        _LOGGER.warning(
                            "batch_stopped_global_deadline",
                            extra={"batch_id": batch_id, "reason": summary.stopped_reason},
                        )
                        break

                    if breaker.is_open:
                        summary.stopped_reason = breaker.tripped_reason
                        break

                    repo_timeout = min(
                        float(self.settings.max_repo_runtime_seconds),
                        max(30.0, remaining_global - 15.0),
                    )
                    outcome = self._execute_single_repo(
                        batch_id=batch_id,
                        repo=repo,
                        task=task,
                        dry_run=dry_run,
                        timeout_seconds=repo_timeout,
                        breaker=breaker,
                        runner_fn=runner_fn,
                    )
                    summary.outcomes.append(outcome)
            else:
                for idx in range(0, len(pending_repos), max_workers):
                    if self._shutdown_event.is_set():
                        summary.stopped_reason = "graceful_shutdown_signal"
                        break
                    remaining_global = global_deadline - time.monotonic()
                    if remaining_global < 45.0:
                        summary.stopped_reason = f"global_runtime_budget_exhausted ({global_limit}s)"
                        break
                    if breaker.is_open:
                        summary.stopped_reason = breaker.tripped_reason
                        break
                    chunk = pending_repos[idx : idx + max_workers]
                    repo_timeout = min(
                        float(self.settings.max_repo_runtime_seconds),
                        max(30.0, remaining_global - 15.0),
                    )
                    with concurrent.futures.ThreadPoolExecutor(max_workers=len(chunk)) as pool:
                        futs = [
                            pool.submit(
                                self._execute_single_repo,
                                batch_id=batch_id,
                                repo=repo,
                                task=task,
                                dry_run=dry_run,
                                timeout_seconds=repo_timeout,
                                breaker=breaker,
                                runner_fn=runner_fn,
                            )
                            for repo in chunk
                        ]
                        for fut in futs:
                            summary.outcomes.append(fut.result())

            summary.status = "completed_with_stop" if summary.stopped_reason else "completed"
        except Exception as exc:  # noqa: BLE001
            _LOGGER.exception("batch_fatal_error", extra={"batch_id": batch_id})
            summary.status = "failed"
            summary.stopped_reason = redact_secrets(str(exc))
        finally:
            summary.finished_at = time.time()
            self.reaper.reap_stale()
            self.store.finish_batch(batch_id, summary.status, summary.stopped_reason)
            self._restore_signal_handlers(prev_signals)
            self._is_running = False
            self._active_lock.release()

            if report_path:
                self._write_report(report_path, summary)
            if not no_notify:
                self._send_batch_digest(summary)

        return summary

    def _execute_single_repo(
        self,
        *,
        batch_id: str,
        repo: str,
        task: str,
        dry_run: bool,
        timeout_seconds: float,
        breaker: InfrastructureCircuitBreaker,
        runner_fn: Callable[[str, str, bool, str], dict[str, Any]],
    ) -> RepoExecutionOutcome:
        t0 = time.monotonic()
        run_id = f"{batch_id}-{uuid.uuid4().hex[:8]}"

        quota = self.store.check_quotas(
            repo_full_name=repo,
            max_prs_per_day=self.settings.max_prs_per_run,
            max_tokens_per_day=self.settings.max_tokens_per_run,
            max_prs_per_repo_per_day=self.settings.max_prs_per_repo_per_day,
            max_tasks_impl_per_repo_per_day=self.settings.max_tasks_implemented_per_repo_per_day,
            max_tasks_evaluated_per_repo=self.settings.max_tasks_evaluated_per_repo,
        )
        if not quota.allowed:
            _LOGGER.info("repo_skipped_quota", extra={"repo": repo, "reason": quota.reason})
            return RepoExecutionOutcome(
                repo, "budget_exceeded", time.monotonic() - t0, error=quota.reason
            )

        gh_token = (
            self.settings.github_token.get_secret_value() if self.settings.github_token else None
        )
        perm_ok, perm_reason = self.preflight_fn(repo, gh_token, dry_run)
        if not perm_ok:
            self.store.save_checkpoint(
                batch_id, repo, "skipped_permissions", error_summary=perm_reason
            )
            return RepoExecutionOutcome(
                repo, "skipped_permissions", time.monotonic() - t0, error=perm_reason
            )

        owner_token = self.store.acquire_lock(repo, ttl_seconds=self.settings.lock_ttl_seconds)
        if not owner_token:
            return RepoExecutionOutcome(
                repo, "skipped_locked", time.monotonic() - t0, error="Locked by another worker"
            )

        hb_stop = threading.Event()
        hb_thread = self._start_heartbeat(repo, owner_token, hb_stop)

        try:
            self.healer.ensure_healthy(repo)
            self.store.save_checkpoint(batch_id, repo, "running", last_step="dispatch")

            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = pool.submit(runner_fn, repo, task, dry_run, run_id)
            try:
                result = future.result(timeout=max(30.0, timeout_seconds))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

            status_str = str(result.get("status", "error"))
            pr_url = result.get("pr_url")
            pr_number = result.get("pr_number")
            draft = result.get("draft")
            task_category = result.get("task_category")
            branch_name = result.get("branch_name")
            tokens_used = int(
                result.get("tokens_used", result.get("tokens_spent", 0)) or 0
            )
            err_msg = result.get("error") or (
                result.get("reason")
                if status_str in {"error", "failed_verification", "blocked_secret", "budget_exceeded"}
                else None
            )
            pr_opened = 1 if (status_str == "pr_opened" and not dry_run) else 0
            task_impl = 1 if status_str in ("pr_opened", "dry_run_passed") else 0
            update_global = not bool(result.get("_global_recorded")) or self.store.is_postgres

            self.store.record_usage(
                repo_full_name=repo,
                tokens_delta=tokens_used,
                tasks_evaluated_delta=1,
                tasks_implemented_delta=task_impl,
                prs_opened_delta=pr_opened,
                update_global=update_global,
            )
            self.store.save_checkpoint(
                batch_id=batch_id,
                repo_full_name=repo,
                status_str=status_str,
                last_step=str(result.get("last_step", "done")),
                pr_url=pr_url,
                error_summary=err_msg,
            )
            breaker.record_success()
            return RepoExecutionOutcome(
                repo_full_name=repo,
                status=status_str,
                duration_seconds=time.monotonic() - t0,
                pr_url=pr_url,
                pr_number=pr_number,
                draft=draft,
                task_category=task_category,
                branch_name=branch_name,
                tokens_used=tokens_used,
                error=err_msg,
            )

        except concurrent.futures.TimeoutError:
            err = f"Repository exceeded MAX_REPO_RUNTIME_SECONDS ({timeout_seconds:.0f}s)"
            _LOGGER.error("repo_runtime_timeout", extra={"repo": repo, "error": err})
            self.reaper.reap_for_run(run_id)
            self.store.save_checkpoint(batch_id, repo, "timeout", error_summary=err)
            return RepoExecutionOutcome(repo, "timeout", time.monotonic() - t0, error=err)

        except Exception as exc:  # noqa: BLE001
            err = redact_secrets(f"{type(exc).__name__}: {exc}")
            _LOGGER.exception("repo_isolated_failure", extra={"repo": repo, "error": err})
            self.reaper.reap_for_run(run_id)
            self.store.save_checkpoint(batch_id, repo, "error", error_summary=err)
            if is_infra_exception(exc):
                breaker.record_infra_failure(err)
            return RepoExecutionOutcome(repo, "error", time.monotonic() - t0, error=err)

        finally:
            hb_stop.set()
            hb_thread.join(timeout=2.0)
            self.store.release_lock(repo, owner_token)

    def _send_batch_digest(self, summary: BatchSummary) -> bool:
        if not self.notifier.webhook_url:
            return False
        counts: dict[str, int] = {}
        for outcome in summary.outcomes:
            counts[outcome.status] = counts.get(outcome.status, 0) + 1
        color = (
            0x22C55E
            if summary.status == "completed"
            else 0xF59E0B
            if summary.status == "completed_with_stop"
            else 0xEF4444
        )
        fields = [
            {"name": key, "value": str(val), "inline": True}
            for key, val in sorted(counts.items())
        ]
        if summary.stopped_reason:
            fields.append(
                {
                    "name": "Stopped Reason",
                    "value": redact_secrets(summary.stopped_reason)[:1000],
                    "inline": False,
                }
            )
        payload = {
            "embeds": [
                {
                    "title": f"Daily Maintainer Batch: {summary.status}",
                    "description": (
                        f"Batch `{summary.batch_id}` finished in "
                        f"{summary.finished_at - summary.started_at:.1f}s"
                    ),
                    "color": color,
                    "fields": fields[:20],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "footer": {"text": "Autonomous GitHub Repo Maintainer"},
                }
            ]
        }
        return self.notifier.send_payload(payload)

    @staticmethod
    def _write_report(report_path: Path, summary: BatchSummary) -> None:
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            safe = redact_secrets(json.dumps(asdict(summary), indent=2, default=str))
            report_path.write_text(safe, encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error(
                "batch_report_write_failed",
                extra={"path": str(report_path), "error": str(exc)},
            )


class DailySchedulerLoop:
    """Built-in async UTC daily scheduler with duplicate-day protection."""

    def __init__(
        self,
        settings: Settings,
        orchestrator: ProductionBatchOrchestrator,
    ) -> None:
        self.settings: Settings = settings
        self.orchestrator: ProductionBatchOrchestrator = orchestrator
        self._last_run_day: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        """Start the background asyncio scheduler task if not already running."""
        if self._task is None:
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run(), name="daily-utc-scheduler")

    async def stop(self) -> None:
        """Stop the scheduler task cleanly."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def should_trigger_now(self, now: datetime) -> bool:
        """Return True if `now` (UTC) is at/after the configured daily time and hasn't run today."""
        utc_now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        today = utc_now.strftime("%Y-%m-%d")
        if self._last_run_day == today:
            return False
        if (utc_now.hour, utc_now.minute) < (
            self.settings.scheduler_utc_hour,
            self.settings.scheduler_utc_minute,
        ):
            return False
        if self.orchestrator.store.has_scheduled_batch_on_date(today):
            self._last_run_day = today
            return False
        return True

    async def tick_once(self, now: datetime | None = None) -> bool:
        """Evaluate one scheduler tick; returns True if a batch was launched."""
        current = now or datetime.now(timezone.utc)
        if not self.should_trigger_now(current):
            return False
        utc_now = (
            current.astimezone(timezone.utc)
            if current.tzinfo
            else current.replace(tzinfo=timezone.utc)
        )
        today = utc_now.strftime("%Y-%m-%d")
        self._last_run_day = today
        report_file = self.settings.reports_dir / f"daily-{today}.json"
        _LOGGER.info("scheduler_triggering_daily_batch", extra={"date": today})
        try:
            await asyncio.to_thread(
                self.orchestrator.run_daily_batch,
                dry_run=self.settings.scheduled_dry_run,
                resume=True,
                report_path=report_file,
                trigger="scheduler",
            )
            return True
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("scheduler_batch_failed", extra={"error": str(exc)})
            return False

    async def _run(self) -> None:
        _LOGGER.info(
            "daily_utc_scheduler_started",
            extra={
                "utc_hour": self.settings.scheduler_utc_hour,
                "utc_minute": self.settings.scheduler_utc_minute,
                "dry_run": self.settings.scheduled_dry_run,
            },
        )
        while not self._stop_event.is_set():
            await self.tick_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=20.0)
            except asyncio.TimeoutError:
                continue
