"""Unified facade & CLI entrypoint for the upgraded production backend engine."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.agent.orchestrator import (
    BatchSummary,
    DailySchedulerLoop,
    ProductionBatchOrchestrator,
    RepoExecutionOutcome,
)
from src.agent.resilience import (
    InfrastructureCircuitBreaker,
    WorkspaceHealer,
    retry_with_backoff,
)
from src.api.app import create_app
from src.api.state_store import ControlPlaneStore
from src.config import Settings
from src.github_tools.preflight import check_repo_permissions
from src.guards.state_store import ProductionStateStore, RepoQuotaStatus
from src.logging_config import configure_logging
from src.sandbox.reaper import DockerReaper

__all__ = [
    "BatchSummary",
    "DailySchedulerLoop",
    "DockerReaper",
    "InfrastructureCircuitBreaker",
    "ProductionBatchOrchestrator",
    "ProductionStateStore",
    "RepoExecutionOutcome",
    "RepoQuotaStatus",
    "Settings",
    "WorkspaceHealer",
    "app",
    "build_cli_parser",
    "check_repo_permissions",
    "create_app",
    "main",
    "retry_with_backoff",
]


def build_cli_parser() -> argparse.ArgumentParser:
    """Build the production backend CLI parser."""
    parser = argparse.ArgumentParser(
        prog="python -m src.production_backend",
        description="Autonomous GitHub Repo Maintainer — Production Backend Engine",
    )
    parser.add_argument("--serve", action="store_true", help="Run the FastAPI Control Plane server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for --serve (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port for --serve (default: 8000)")
    parser.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Allow binding --serve to non-localhost without CONTROL_PLANE_TOKEN",
    )
    parser.add_argument("--run-daily", action="store_true", help="Execute one crash-proof daily maintenance batch")
    parser.add_argument("--check", action="store_true", help="Run preflight health checks (DB, Docker, config)")
    parser.add_argument("--status", action="store_true", help="Print today's UTC budgets and active locks")
    parser.add_argument(
        "--task",
        default="auto",
        choices=["auto", "docs_sync", "tests_hygiene", "dependency_update", "issue_to_code"],
    )
    parser.add_argument("--dry-run", action="store_true", help="Run without pushing or opening PRs")
    parser.add_argument("--inspect-only", action="store_true", help="Inspect repositories without editing")
    parser.add_argument("--no-notify", action="store_true", help="Suppress Discord digest notifications")
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Skip repos completed today (UTC)",
    )
    parser.add_argument("--max-runtime", type=int, default=None, help="Override MAX_GLOBAL_RUNTIME_SECONDS")
    parser.add_argument("--report", type=Path, default=None, help="Write JSON batch report to path")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _store_from_settings(settings: Settings) -> ProductionStateStore:
    db_url = settings.database_url.get_secret_value() if settings.database_url else None
    return ProductionStateStore(
        db_path=settings.state_db_path or Path("data/agent_state.db"),
        database_url=db_url,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `python -m src.production_backend`."""
    args = build_cli_parser().parse_args(argv)
    settings = Settings()
    configure_logging("DEBUG" if args.verbose else settings.log_level)
    store = _store_from_settings(settings)
    reaper = DockerReaper(max_age_seconds=settings.sandbox_timeout_seconds + 120)

    if args.check:
        report: dict[str, Any] = {
            "database_ok": store.ping(),
            "database_backend": "postgresql" if store.is_postgres else "sqlite-wal",
            "docker_healthy": reaper.is_healthy(),
            "opted_in_repos": len(settings.repo_list),
            "paused_repos": len(settings.paused_repos),
            "github_token_set": bool(settings.github_token),
            "gemini_key_set": bool(settings.gemini_api_keys),
            "scheduler_enabled": settings.scheduler_enabled,
        }
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0 if report["database_ok"] else 1

    if args.status:
        sys.stdout.write(json.dumps(store.get_daily_status(), indent=2, default=str) + "\n")
        return 0

    if args.serve:
        is_local = args.host in {"127.0.0.1", "localhost", "::1"}
        token_set = bool(
            settings.control_plane_token and settings.control_plane_token.get_secret_value().strip()
        )
        if not is_local and not token_set and not args.allow_unauthenticated:
            sys.stderr.write(
                "Refusing to bind --serve to non-localhost without CONTROL_PLANE_TOKEN configured.\n"
            )
            return 1
        import uvicorn

        cp_store = ControlPlaneStore()
        uvicorn.run(
            create_app(store=cp_store),
            host=args.host,
            port=args.port,
            log_level="debug" if args.verbose else settings.log_level.lower(),
        )
        return 0

    if args.run_daily:
        orchestrator = ProductionBatchOrchestrator(settings=settings, state_store=store)
        summary = orchestrator.run_daily_batch(
            task=args.task,
            dry_run=args.dry_run,
            inspect_only=args.inspect_only,
            resume=args.resume,
            no_notify=args.no_notify,
            max_global_runtime_override=args.max_runtime,
            report_path=args.report,
        )
        sys.stdout.write(json.dumps(asdict(summary), indent=2, default=str) + "\n")
        return 0 if summary.status in ("completed", "completed_with_stop") else 1

    build_cli_parser().print_help()
    return 0


def __getattr__(name: str) -> Any:
    """Lazily resolve `app` so facade imports perform no filesystem side effects."""
    if name == "app":
        from src.api import app as app_module

        return app_module.app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    raise SystemExit(main())
