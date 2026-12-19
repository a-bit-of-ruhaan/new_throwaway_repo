"""CLI entry point for Autonomous GitHub Repo Maintainer."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from collections.abc import Sequence
from pathlib import Path

from src.agent import AgentDependencies, AgentRunSummary, GeminiLLMClient, run_repo_maintenance
from src.agent.orchestrator import ProductionBatchOrchestrator
from src.agent.resilience import WorkspaceHealer
from src.agent.scheduler import fair_repository_order
from src.config import Settings, get_settings
from src.github_tools import GitHubClient, GitWorkspaceManager
from src.guards.budget import BudgetGuard
from src.guards.repository_lock import repository_lock
from src.guards.state_store import ProductionStateStore
from src.logging_config import configure_logging, get_logger
from src.notifications import (
    DiscordNotifier,
    render_markdown_summary,
    write_step_summary,
)
from src.notifications.reporting import export_json_report
from src.sandbox import DockerReaper, DockerSandboxRunner
from src.scaffolder import (
    IdeaSpec,
    parse_ideas_from_issues,
    parse_ideas_markdown,
    propose_module_extraction,
    scaffold_idea_repo,
)

_LOGGER = get_logger("cli.main")

_FAILURE_EXIT_STATUSES: frozenset[str] = frozenset({"error", "blocked_secret"})


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser supporting Phases 1–6."""
    parser = argparse.ArgumentParser(
        prog="python -m src.main",
        description="Autonomous GitHub Repo Maintainer CLI",
    )
    target_group = parser.add_mutually_exclusive_group()
    target_group.add_argument(
        "--check",
        action="store_true",
        help="Validate configuration, budgets, and Docker daemon health without running the agent.",
    )
    target_group.add_argument(
        "--test-notify",
        action="store_true",
        help="Send a test Discord webhook notification to verify configuration.",
    )
    target_group.add_argument(
        "--repo",
        type=str,
        help="Run maintenance on one opted-in repository (OWNER/REPO).",
    )
    target_group.add_argument(
        "--all",
        action="store_true",
        help="Run maintenance sequentially across all configured opted-in repositories.",
    )
    parser.add_argument(
        "--task",
        choices=("auto", "docs_sync", "tests_hygiene", "dependency_update", "issue_to_code"),
        default="auto",
        help="Task category preference (default: auto).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run inspect -> plan -> code -> sandbox -> secret_scan without pushing or opening PRs.",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Suppress Discord notifications for this invocation.",
    )
    parser.add_argument(
        "--summary-file",
        type=Path,
        default=None,
        help="Write Markdown run summary to PATH (in addition to $GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--scaffold-ideas",
        action="store_true",
        help="Inspect configured IDEAS_REPO and scaffold approved ideas.",
    )
    parser.add_argument(
        "--propose-extractions",
        action="store_true",
        help="Scan target repositories for reusable modules and open extraction proposal issues.",
    )
    parser.add_argument("--audit", action="store_true", help="Print an implementation and configuration audit summary.")
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True, help="Skip repositories already completed today (UTC) via durable checkpoints (use --no-resume to force rerun).")
    parser.add_argument("--status", action="store_true", help="Print current budget and daily state.")
    parser.add_argument("--report", type=Path, default=None, help="Export machine-readable JSON report to PATH.")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose DEBUG operational logging.")
    parser.add_argument("--max-runtime", type=int, default=None, help="Override the global run time limit in seconds.")
    parser.add_argument("--max-retries", type=int, default=None, help="Override bounded correction attempts.")
    parser.add_argument("--inspect-only", action="store_true", help="Inspect repositories and skip implementation and writes.")
    parser.add_argument("--serve", action="store_true", help="Run the FastAPI Control Plane server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for --serve (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Bind port for --serve (default: 8000).")
    parser.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Allow binding --serve to non-localhost without CONTROL_PLANE_TOKEN (not recommended).",
    )
    return parser


def build_notifier(settings: Settings) -> DiscordNotifier:
    """Construct a DiscordNotifier from Settings."""
    return DiscordNotifier(
        webhook_url=settings.discord_webhook_url,
        timeout_seconds=settings.notification_timeout_seconds,
        notify_on_no_action=settings.notify_on_no_action,
    )


_build_notifier = build_notifier


def _run_health_check(settings: Settings) -> int:
    budget = BudgetGuard(
        max_prs=settings.max_prs_per_run,
        max_tokens=settings.max_tokens_per_run,
        max_repos=settings.max_repos_per_day,
        db_path=settings.state_db_path,
    )
    runner = DockerSandboxRunner()
    docker_ok = runner.health_check()

    _LOGGER.info(
        "health_check_completed",
        extra={
            "app_env": settings.app_env,
            "repos_count": len(settings.repo_list),
            "max_prs": budget.max_prs,
            "max_tokens": budget.max_tokens,
            "max_repos": budget.max_repos,
            "docker_healthy": docker_ok,
        },
    )
    sys.stdout.write(
        f"Config OK | env={settings.app_env} | repos={len(settings.repo_list)} "
        f"| max_prs={budget.max_prs} | max_tokens={budget.max_tokens} | docker_healthy={docker_ok}\n"
    )
    return 0


def _run_test_notify(settings: Settings) -> int:
    if not settings.discord_webhook_url:
        _LOGGER.error("test_notify_missing_webhook")
        sys.stderr.write("DISCORD_WEBHOOK_URL is not configured.\n")
        return 1

    notifier = _build_notifier(settings)
    ok = notifier.send_test_message()
    if ok:
        _LOGGER.info("test_notify_succeeded")
        sys.stdout.write("Discord test notification sent successfully.\n")
        return 0

    _LOGGER.error("test_notify_failed")
    sys.stderr.write("Failed to deliver Discord test notification.\n")
    return 1


def build_dependencies(settings: Settings) -> AgentDependencies:
    """Construct runtime AgentDependencies from Settings."""
    if settings.github_token is None or not settings.github_token.get_secret_value():
        raise ValueError("GITHUB_TOKEN is required to run repository maintenance.")
    gemini_keys = settings.gemini_api_keys
    if not gemini_keys:
        raise ValueError("GEMINI_API_KEY (or a backup Gemini key) is required to run repository maintenance.")

    github_token = settings.github_token.get_secret_value()
    primary_gemini_key = gemini_keys[0]
    backup_gemini_keys = gemini_keys[1:]

    budget_guard = BudgetGuard(
        max_prs=settings.max_prs_per_run,
        max_tokens=settings.max_tokens_per_run,
        max_repos=settings.max_repos_per_day,
        db_path=settings.state_db_path,
    )
    sandbox_runner = DockerSandboxRunner()
    git_ops = GitWorkspaceManager(
        workspace_dir=settings.workspace_dir,
        github_token=github_token,
        allowed_repos=settings.repo_list,
        author_name=settings.git_author_name,
        author_email=settings.git_author_email,
    )
    github_client = GitHubClient(
        github_token=github_token,
        allowed_repos=settings.repo_list,
        budget_guard=budget_guard,
        ideas_repo=settings.ideas_repo,
    )
    llm_client = GeminiLLMClient(
        api_key=primary_gemini_key,
        model=settings.gemini_model,
        budget_guard=budget_guard,
        backup_api_keys=backup_gemini_keys,
    )
    return AgentDependencies(
        settings=settings,
        budget_guard=budget_guard,
        sandbox_runner=sandbox_runner,
        git_ops=git_ops,
        github_client=github_client,
        llm_client=llm_client,
    )


_build_dependencies = build_dependencies


def _format_summary_line(summary: AgentRunSummary) -> str:
    return (
        f"repo={summary.repo_full_name} status={summary.status} "
        f"branch={summary.branch_name or '-'} pr={summary.pr_url or '-'} "
        f"attempts={summary.attempts} tokens={summary.tokens_spent} "
        f"reason={summary.reason}"
    )


def _run_scaffold_ideas(
    deps: AgentDependencies,
    settings: Settings,
    notifier: DiscordNotifier,
    *,
    dry_run: bool,
    no_notify: bool,
) -> int:
    if not settings.ideas_repo:
        _LOGGER.error("ideas_repo_not_configured")
        sys.stderr.write("IDEAS_REPO must be configured to use --scaffold-ideas.\n")
        return 1

    issues = deps.github_client.list_ai_ready_issues(
        settings.ideas_repo,
        label=settings.ideas_approved_label,
    )
    ideas: list[IdeaSpec] = parse_ideas_from_issues(
        issues,
        approved_label=settings.ideas_approved_label,
    )
    ideas_md = deps.github_client.get_file_content(settings.ideas_repo, "ideas.md")
    if ideas_md:
        ideas.extend(parse_ideas_markdown(ideas_md))

    seen_names: set[str] = set()
    unique_ideas: list[IdeaSpec] = []
    for idea in ideas:
        if idea.repo_name not in seen_names:
            seen_names.add(idea.repo_name)
            unique_ideas.append(idea)

    exit_code = 0
    for idea in unique_ideas:
        res = scaffold_idea_repo(
            idea,
            deps=deps,
            ideas_repo=settings.ideas_repo,
            dry_run=dry_run,
        )
        sys.stdout.write(
            f"scaffold={res.idea_repo_name} status={res.status} "
            f"url={res.repo_url or '-'} reason={res.reason}\n"
        )
        if not no_notify:
            notifier.notify_scaffold_result(res)
        if res.status in {"blocked_secret", "error"}:
            exit_code = 1
    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning process exit code."""
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        settings = get_settings()
        configure_logging("DEBUG" if args.verbose else settings.log_level)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Fatal configuration error: {exc}\n")
        return 1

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

        uvicorn.run(
            "src.api.app:app",
            host=args.host,
            port=args.port,
            log_level="debug" if args.verbose else settings.log_level.lower(),
        )
        return 0

    if args.check:
        return _run_health_check(settings)

    if args.test_notify:
        return _run_test_notify(settings)

    if args.status:
        budget = BudgetGuard(
            max_prs=settings.max_prs_per_run,
            max_tokens=settings.max_tokens_per_run,
            max_repos=settings.max_repos_per_day,
            db_path=settings.state_db_path,
        )
        snapshot = budget.snapshot()
        db_url = settings.database_url.get_secret_value() if settings.database_url else None
        store = ProductionStateStore(
            db_path=settings.state_db_path or Path("data/agent_state.db"),
            database_url=db_url,
        )
        daily = store.get_daily_status(snapshot.usage_date)
        sys.stdout.write(
            f"usage_date={snapshot.usage_date} backend={daily['backend']} "
            f"prs={snapshot.prs_opened}/{budget.max_prs} "
            f"tokens={snapshot.tokens_spent}/{budget.max_tokens} "
            f"repos={snapshot.repos_created}/{budget.max_repos} "
            f"active_locks={len(daily['active_locks'])}\n"
        )
        return 0

    if args.audit:
        sys.stdout.write(
            "Audit: multi-repository batch orchestrator, PostgreSQL/SQLite WAL state store, "
            "atomic locks with heartbeats, branch and secret guards, Docker sandbox runner & reaper, "
            "LangGraph maintenance graph, tiered PR policy, and reporting are implemented. "
            "Live Gemini, GitHub, Docker, and remote PostgreSQL verification depend on configured services.\n"
        )
        return 0

    if args.max_retries is not None:
        settings = settings.model_copy(update={"agent_max_retries": args.max_retries})
    if args.max_runtime is not None:
        settings = settings.model_copy(update={"max_global_runtime_seconds": args.max_runtime})

    repos: list[str] = []
    if args.repo:
        repos = [args.repo]
    elif args.all:
        repos = settings.repo_list
        if not repos:
            _LOGGER.error("no_repos_configured")
            sys.stderr.write("No opted-in repositories configured in OPTED_IN_REPOS.\n")
            return 1
        repos = fair_repository_order(repos, date.today())
    elif args.propose_extractions and not args.scaffold_ideas:
        repos = settings.repo_list
        if not repos:
            _LOGGER.error("no_repos_configured")
            sys.stderr.write("No opted-in repositories configured for extraction proposals.\n")
            return 1
    elif not args.scaffold_ideas:
        parser.print_help()
        return 1

    try:
        deps = _build_dependencies(settings)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.error("dependency_init_failed", extra={"error": str(exc)})
        sys.stderr.write(f"Configuration error: {exc}\n")
        return 1

    summaries: list[AgentRunSummary] = []
    notifier = _build_notifier(settings)
    exit_code = 0

    try:
        if args.all and not args.propose_extractions and not args.scaffold_ideas:
            db_url = settings.database_url.get_secret_value() if settings.database_url else None
            prod_store = ProductionStateStore(
                db_path=settings.state_db_path or Path("data/agent_state.db"),
                database_url=db_url,
            )

            def _run_via_cli(repo: str, task: str, dry_run: bool, run_id: str) -> dict[str, object]:
                res = run_repo_maintenance(
                    deps=deps,
                    repo_full_name=repo,
                    requested_task=task,  # type: ignore[arg-type]
                    dry_run=dry_run,
                    inspect_only=bool(args.inspect_only),
                    run_id=run_id,
                )
                payload = res.model_dump()
                payload["_global_recorded"] = True
                return payload

            orchestrator = ProductionBatchOrchestrator(
                settings=settings,
                state_store=prod_store,
                run_single_repo_fn=_run_via_cli,
                notifier=notifier,
            )
            batch_summary = orchestrator.run_daily_batch(
                repos=repos,
                task=args.task,
                dry_run=bool(args.dry_run),
                inspect_only=bool(args.inspect_only),
                resume=bool(args.resume),
                no_notify=bool(args.no_notify),
                max_global_runtime_override=args.max_runtime,
                report_path=args.report,
            )
            for outcome in batch_summary.outcomes:
                mapped_status = outcome.status if outcome.status in {
                    "pr_opened",
                    "dry_run_passed",
                    "no_action",
                    "deferred",
                    "awaiting_human_approval",
                    "failed_verification",
                    "blocked_secret",
                    "budget_exceeded",
                    "error",
                } else ("no_action" if outcome.status.startswith("skipped_") else "error")
                summary_item = AgentRunSummary(
                    repo_full_name=outcome.repo_full_name,
                    status=mapped_status,  # type: ignore[arg-type]
                    task_category=outcome.task_category,
                    branch_name=outcome.branch_name,
                    pr_url=outcome.pr_url,
                    pr_number=outcome.pr_number,
                    draft=outcome.draft,
                    tokens_spent=outcome.tokens_used,
                    reason=outcome.error or outcome.status,
                )
                summaries.append(summary_item)
                sys.stdout.write(_format_summary_line(summary_item) + "\n")
                if not args.no_notify:
                    notifier.notify_run(summary_item)
        else:
            healer = WorkspaceHealer(settings.workspace_dir)
            reaper = DockerReaper(max_age_seconds=settings.sandbox_timeout_seconds + 120)
            for repo_name in repos:
                if repo_name.strip().lower() in {paused.strip().lower() for paused in settings.paused_repos}:
                    summary = AgentRunSummary(
                        repo_full_name=repo_name,
                        status="no_action",
                        reason="Repository is paused by PAUSED_REPOS.",
                    )
                else:
                    lock_path = settings.state_db_path or Path("data/agent_state.db")
                    try:
                        healer.ensure_healthy(repo_name)
                        with repository_lock(
                            lock_path,
                            repo_name,
                            ttl_seconds=settings.lock_ttl_seconds,
                        ):
                            summary = run_repo_maintenance(
                                deps=deps,
                                repo_full_name=repo_name,
                                requested_task=args.task,
                                dry_run=bool(args.dry_run),
                                inspect_only=bool(args.inspect_only),
                            )
                    except TimeoutError as exc:
                        reaper.reap_stale()
                        summary = AgentRunSummary(
                            repo_full_name=repo_name,
                            status="error",
                            reason=str(exc),
                        )
                    except Exception as exc:  # noqa: BLE001
                        reaper.reap_stale()
                        summary = AgentRunSummary(
                            repo_full_name=repo_name,
                            status="error",
                            reason=f"Repository processing failed safely: {exc}",
                        )
                summaries.append(summary)
                _LOGGER.info(
                    "repo_maintenance_finished",
                    extra={
                        "repo": summary.repo_full_name,
                        "status": summary.status,
                        "branch": summary.branch_name,
                        "pr_number": summary.pr_number,
                        "attempts": summary.attempts,
                        "tokens_spent": summary.tokens_spent,
                    },
                )
                sys.stdout.write(_format_summary_line(summary) + "\n")

                if not args.no_notify:
                    notifier.notify_run(summary)

                if args.propose_extractions:
                    repo_path = deps.git_ops.clone_or_refresh(repo_name)
                    prop_res = propose_module_extraction(
                        repo_full_name=repo_name,
                        repo_path=repo_path,
                        deps=deps,
                        dry_run=bool(args.dry_run),
                    )
                    sys.stdout.write(
                        f"extraction={prop_res.repo_full_name} status={prop_res.status} "
                        f"folder={prop_res.folder_path or '-'} issue={prop_res.issue_url or '-'}\n"
                    )
                    if not args.no_notify:
                        notifier.notify_extraction_proposal(prop_res)

        if not args.no_notify and args.all and len(summaries) > 1 and (args.propose_extractions or args.scaffold_ideas):
            notifier.notify_batch_digest(
                summaries=summaries,
                prs_used=deps.budget_guard.prs_opened,
                max_prs=deps.budget_guard.max_prs,
                tokens_used=deps.budget_guard.tokens_spent,
                max_tokens=deps.budget_guard.max_tokens,
            )

        if summaries:
            markdown = render_markdown_summary(
                summaries=summaries,
                prs_used=deps.budget_guard.prs_opened,
                max_prs=deps.budget_guard.max_prs,
                tokens_used=deps.budget_guard.tokens_spent,
                max_tokens=deps.budget_guard.max_tokens,
                dry_run=bool(args.dry_run),
            )
            write_step_summary(markdown)
            if args.summary_file is not None:
                write_step_summary(markdown, summary_path=args.summary_file)
            if args.report is not None and not (args.all and not args.propose_extractions and not args.scaffold_ideas):
                export_json_report(summaries, args.report)

        if args.scaffold_ideas:
            scaffold_rc = _run_scaffold_ideas(
                deps=deps,
                settings=settings,
                notifier=notifier,
                dry_run=bool(args.dry_run),
                no_notify=bool(args.no_notify),
            )
            if scaffold_rc != 0:
                exit_code = scaffold_rc
    finally:
        deps.github_client.close()

    if any(item.status in _FAILURE_EXIT_STATUSES for item in summaries):
        return 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
