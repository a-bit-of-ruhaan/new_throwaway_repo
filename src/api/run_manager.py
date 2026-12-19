"""Single-flight run manager executing LangGraph maintenance and streaming SSE events."""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from src.agent import (
    AgentDependencies,
    AgentRunSummary,
    fair_repository_order,
    stream_repo_maintenance,
)
from src.agent.resilience import WorkspaceHealer
from src.api.schemas import (
    ContextInventory,
    DiffFileItem,
    DiffLineItem,
    DispatchRunRequest,
    NodeExecutionState,
    PushGateItem,
    RunRecord,
)
from src.api.state_store import ControlPlaneStore
from src.config import Settings
from src.github_tools.models import AutonomyTier, DiffStats, TaskCategory
from src.github_tools.policy import resolve_autonomy_tier
from src.guards.budget import BudgetGuard
from src.guards.repository_lock import repository_lock
from src.logging_config import get_logger, redact_secrets
from src.main import build_dependencies, build_notifier
from src.notifications import render_markdown_summary
from src.sandbox import DockerReaper, DockerSandboxRunner
from src.scaffolder import (
    IdeaSpec,
    parse_ideas_from_issues,
    parse_ideas_markdown,
    propose_module_extraction,
    scaffold_idea_repo,
)

_LOGGER = get_logger("api.run_manager")

UI_NODE_LAYOUT: tuple[tuple[str, str, int, int], ...] = (
    ("inspect_repository", "src/agent/inspector.py", 0, 14),
    ("plan_task", "src/agent/nodes.py", 14, 18),
    ("prepare_branch", "src/github_tools/git_ops.py", 32, 5),
    ("generate_changes", "src/agent/nodes.py", 37, 24),
    ("verify_sandbox", "src/sandbox/runner.py", 61, 26),
    ("scan_secrets", "src/guards/secret_scanner.py", 87, 4),
    ("publish_or_stop", "src/github_tools/client.py", 91, 6),
    ("report_run", "src/notifications/", 97, 3),
)

_GRAPH_TO_UI_NODE: dict[str, str] = {
    "inspect_repo": "inspect_repository",
    "plan_task": "plan_task",
    "prepare_branch": "prepare_branch",
    "generate_changes": "generate_changes",
    "run_sandbox": "verify_sandbox",
    "secret_scan": "scan_secrets",
    "publish_pr": "publish_or_stop",
}


def _initial_node_states() -> dict[str, NodeExecutionState]:
    return {
        node_id: NodeExecutionState(
            outcome="PENDING",
            duration="—",
            bar_start=bar_start,
            bar_width=0,
            payload={"node": node_id, "module": module, "status": "pending"},
        )
        for node_id, module, bar_start, _ in UI_NODE_LAYOUT
    }


def _diff_from_changeset(changeset: dict[str, Any] | None) -> tuple[list[DiffFileItem], int, int]:
    """Build a structured unified-diff preview from structured FileEdit objects."""
    if not changeset or not isinstance(changeset.get("edits"), list):
        return [], 0, 0

    files: list[DiffFileItem] = []
    total_lines = 0
    edits = changeset["edits"]
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        path = str(edit.get("path", "unknown"))
        content = redact_secrets(str(edit.get("content", "")))
        action = str(edit.get("action", "update"))
        raw_lines = content.splitlines()
        total_lines += len(raw_lines)
        preview_lines = [
            DiffLineItem(
                type="hunk",
                text=f"@@ {action.upper()} {path} ({len(raw_lines)} line(s)) @@",
            )
        ]
        for idx, line in enumerate(raw_lines[:120], start=1):
            preview_lines.append(DiffLineItem(type="add", o="", n=idx, text=line))
        if len(raw_lines) > 120:
            preview_lines.append(
                DiffLineItem(type="hunk", text=f"... ({len(raw_lines) - 120} more lines truncated)")
            )
        files.append(DiffFileItem(path=path, lines=preview_lines))
    return files, len(edits), total_lines


def _extract_context_inventory(repo_context: str) -> ContextInventory:
    """Measure context files and total chars from formatted repository context."""
    if not repo_context:
        return ContextInventory(files=0, chars=0)
    file_markers = re.findall(r"^--- .+ ---$", repo_context, flags=re.MULTILINE)
    return ContextInventory(
        files=len(file_markers),
        chars=len(repo_context),
    )


def _sanitize_payload(data: Any) -> Any:
    if isinstance(data, str):
        return redact_secrets(data)
    if isinstance(data, dict):
        return {str(k): _sanitize_payload(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_sanitize_payload(v) for v in data]
    return data


def _build_push_gate_matrix(
    *,
    repo: str,
    allowed_repos: list[str],
    state: dict[str, Any],
    summary: AgentRunSummary,
    settings: Settings,
    dry_run: bool,
    inspect_only: bool,
) -> list[PushGateItem]:
    allowlisted = repo.strip().lower() in {r.strip().lower() for r in allowed_repos}
    branch = summary.branch_name or ""
    branch_ok = branch.startswith("ai/")
    sandbox_results = state.get("sandbox_results") or []
    sandbox_passed = bool(state.get("sandbox_passed", False))
    secret_findings = state.get("secret_findings") or []

    changeset = state.get("changeset") or {}
    edits = changeset.get("edits") if isinstance(changeset, dict) else []
    diff_files = [str(e.get("path", "")) for e in edits if isinstance(e, dict)] if isinstance(edits, list) else []
    diff_lines = sum(
        len(str(e.get("content", "")).splitlines())
        for e in (edits or [])
        if isinstance(e, dict)
    )

    tier_detail = "Skipped"
    if summary.task_category and diff_files:
        try:
            resolved = resolve_autonomy_tier(
                task_category=TaskCategory(summary.task_category),
                diff_stats=DiffStats(files=diff_files, insertions=diff_lines, deletions=0),
                tier2_max_diff_lines=settings.tier2_max_diff_lines,
            )
            tier_detail = (
                f"{resolved.value} (suppressed by --dry-run)"
                if dry_run
                else f"{resolved.value} ({diff_lines} lines)"
            )
        except ValueError:
            tier_detail = summary.task_category

    if inspect_only or summary.status == "no_action":
        return [
            PushGateItem(
                label="Allowlisted Repo",
                state="PASS" if allowlisted else "FAIL",
                detail="In OPTED_IN_REPOS" if allowlisted else "Not allowlisted",
            ),
            PushGateItem(label="ai/ Feature Branch", state="SKIP", detail=summary.reason or "Skipped"),
            PushGateItem(label="Verified Sandbox", state="SKIP", detail="Skipped"),
            PushGateItem(label="Clean Secret Scan", state="SKIP", detail="Skipped"),
            PushGateItem(label="Diff Tier Policy", state="SKIP", detail="Skipped"),
            PushGateItem(label="Atomic PR Budget", state="SKIP", detail="Unchanged"),
        ]

    gate_sandbox = (
        PushGateItem(
            label="Verified Sandbox",
            state="PASS" if sandbox_passed else "FAIL",
            detail=f"{len(sandbox_results)} command(s) passed" if sandbox_passed else (summary.reason[:120] or "Sandbox did not pass"),
        )
        if sandbox_results or summary.status == "failed_verification"
        else PushGateItem(label="Verified Sandbox", state="SKIP", detail="Not reached")
    )

    if secret_findings:
        gate_secret = PushGateItem(
            label="Clean Secret Scan",
            state="FAIL",
            detail=f"{len(secret_findings)} finding(s); working tree reset",
        )
    elif sandbox_passed:
        gate_secret = PushGateItem(label="Clean Secret Scan", state="PASS", detail="0 findings")
    else:
        gate_secret = PushGateItem(label="Clean Secret Scan", state="SKIP", detail="Not reached")

    if summary.status == "blocked_secret":
        gate_tier = PushGateItem(label="Diff Tier Policy", state="BLOCKED", detail="Aborted by fail-closed push gate")
    elif summary.status == "pr_opened" or summary.status == "dry_run_passed":
        gate_tier = PushGateItem(label="Diff Tier Policy", state="PASS", detail=tier_detail)
    else:
        gate_tier = PushGateItem(label="Diff Tier Policy", state="SKIP", detail=tier_detail)

    if summary.status == "pr_opened":
        gate_budget = PushGateItem(label="Atomic PR Budget", state="PASS", detail="Reserved in SQLite")
    elif summary.status == "budget_exceeded":
        gate_budget = PushGateItem(label="Atomic PR Budget", state="FAIL", detail="Daily quota exhausted")
    else:
        gate_budget = PushGateItem(label="Atomic PR Budget", state="SKIP", detail="Unchanged (--dry-run)" if dry_run else "Not consumed")

    return [
        PushGateItem(
            label="Allowlisted Repo",
            state="PASS" if allowlisted else "FAIL",
            detail="In OPTED_IN_REPOS" if allowlisted else "Not allowlisted",
        ),
        PushGateItem(
            label="ai/ Feature Branch",
            state="PASS" if branch_ok else "SKIP",
            detail=branch if branch_ok else "No branch created",
        ),
        gate_sandbox,
        gate_secret,
        gate_tier,
        gate_budget,
    ]


class ActiveRunSession:
    """In-memory state and SSE subscriber queues for a currently executing run."""

    def __init__(self, run: RunRecord) -> None:
        self.run: RunRecord = run
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
        self.finished = False

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        with self._lock:
            q.put(("snapshot", self.run.model_dump()))
            if self.finished:
                q.put(("done", {"run_id": self.run.id, "status": self.run.status, "run": self.run.model_dump()}))
            else:
                self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_name: str, data: dict[str, Any]) -> None:
        sanitized = _sanitize_payload(data)
        with self._lock:
            if event_name == "done":
                self.finished = True
            for q in list(self._subscribers):
                q.put((event_name, sanitized))


class RunManager:
    """Single-flight background executor (`MAX_CONCURRENT_REPOSITORIES=1`) for control plane runs."""

    def __init__(
        self,
        store: ControlPlaneStore,
        docker_probe: Callable[[], tuple[bool, str | None]] | None = None,
    ) -> None:
        self.store: ControlPlaneStore = store
        self._docker_probe: Callable[[], tuple[bool, str | None]] = docker_probe or (
            lambda: (DockerSandboxRunner().health_check(), None)
        )
        self._lock = threading.Lock()
        self._active_session: ActiveRunSession | None = None
        self._sessions: dict[str, ActiveRunSession] = {}

    @property
    def active_run_id(self) -> str | None:
        with self._lock:
            if self._active_session and not self._active_session.finished:
                return self._active_session.run.id
            return None

    def get_session(self, run_id: str) -> ActiveRunSession | None:
        with self._lock:
            return self._sessions.get(run_id)

    def validate_and_start(self, req: DispatchRunRequest) -> RunRecord:
        """Validate safety gates (allowlist, single-flight, Docker fail-closed, keys) and launch worker."""
        settings = self.store.get_settings()
        allowed = settings.repo_list

        if req.scope == "repo":
            if not req.repo:
                raise ValueError("Repository is required when scope is 'repo'.")
            if req.repo.strip().lower() not in {r.strip().lower() for r in allowed}:
                raise PermissionError(f"Repository '{req.repo}' is not in OPTED_IN_REPOS.")
            target_repos = [req.repo.strip()]
        else:
            if not allowed and not req.scaffold_ideas:
                raise ValueError("No opted-in repositories configured in OPTED_IN_REPOS.")
            target_repos = fair_repository_order(allowed, date.today())

        # Fail-closed Docker check before non-inspect runs
        if not req.inspect_only:
            docker_ok, docker_err = self._docker_probe()
            if not docker_ok:
                raise RuntimeError(
                    docker_err
                    or "Docker daemon is offline (fail-closed). Start Docker Desktop or enable --inspect-only."
                )

        if settings.github_token is None or not settings.github_token.get_secret_value().strip():
            raise ValueError("GITHUB_TOKEN is required to dispatch a maintenance run.")
        if (
            not req.inspect_only
            and not settings.gemini_api_keys
        ):
            raise ValueError("GEMINI_API_KEY (or a backup Gemini key) is required for planning and code generation runs.")

        run_id = f"run_{uuid.uuid4().hex[:6]}"
        primary_repo = target_repos[0] if target_repos else (settings.ideas_repo or "ideas/scaffold")
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        run = RunRecord(
            id=run_id,
            repo=primary_repo,
            scope=req.scope,
            task=req.task,
            outcome="RUNNING",
            outcome_detail="Dispatched",
            status="running",
            branch="—",
            tier="Dry-Run" if req.dry_run else "Pending",
            dry_run=req.dry_run,
            inspect_only=req.inspect_only,
            no_notify=req.no_notify,
            max_retries=req.max_retries,
            scaffold_ideas=req.scaffold_ideas,
            propose_extractions=req.propose_extractions,
            timestamp=now_utc,
            osv_status="unknown",
            osv_detail="Pending repository inspection.",
            context=ContextInventory(files=0, chars=0),
            node_states=_initial_node_states(),
        )

        with self._lock:
            if self._active_session and not self._active_session.finished:
                raise BlockingIOError(
                    f"Run '{self._active_session.run.id}' is already active (MAX_CONCURRENT_REPOSITORIES=1)."
                )
            session = ActiveRunSession(run)
            self._active_session = session
            self._sessions[run_id] = session

        self.store.save_run(run)

        worker = threading.Thread(
            target=self._execute_worker,
            args=(session, req, settings, target_repos),
            daemon=True,
            name=f"run-{run_id}",
        )
        worker.start()
        return run

    def cancel_run(self, run_id: str) -> bool:
        """Signal cooperative cancellation for an active run."""
        session = self.get_session(run_id)
        if session is None or session.finished:
            return False
        session.cancel_event.set()
        _LOGGER.warning("run_cancellation_requested", extra={"run_id": run_id})
        return True

    def stream_events(self, run_id: str) -> Iterator[str]:
        """Yield formatted Server-Sent Events for `run_id`."""
        session = self.get_session(run_id)
        if session is None:
            saved = self.store.get_run(run_id)
            if saved is None:
                yield f"event: error\ndata: {json.dumps({'error': 'Run not found'})}\n\n"
                return
            yield f"event: snapshot\ndata: {json.dumps(saved.model_dump())}\n\n"
            yield f"event: done\ndata: {json.dumps({'run_id': saved.id, 'status': saved.status, 'run': saved.model_dump()})}\n\n"
            return

        q = session.subscribe()
        try:
            while True:
                try:
                    event_name, payload = q.get(timeout=15.0)
                    yield f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
                    if event_name == "done":
                        break
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            session.unsubscribe(q)

    def _emit_log(self, session: ActiveRunSession, level: str, mod: str, msg: str) -> None:
        safe_msg = redact_secrets(msg)
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        session.publish(
            "log",
            {
                "id": f"log-{int(time.time() * 1000)}",
                "ts": ts,
                "level": level,
                "mod": mod,
                "msg": safe_msg,
            },
        )

    def _execute_worker(
        self,
        session: ActiveRunSession,
        req: DispatchRunRequest,
        base_settings: Settings,
        target_repos: list[str],
    ) -> None:
        started = time.monotonic()
        run = session.run
        eff_settings = base_settings.model_copy(update={"agent_max_retries": req.max_retries})
        if req.inspect_only and not eff_settings.gemini_api_keys:
            # inspect_only never invokes the LLM, provide placeholder for dependency builder
            eff_settings = eff_settings.model_copy(update={"gemini_api_key": "inspect-only-unused"})  # type: ignore[arg-type]

        deps: AgentDependencies | None = None
        summaries: list[AgentRunSummary] = []
        last_state: dict[str, Any] = {}
        notifier = build_notifier(eff_settings)
        healer = WorkspaceHealer(eff_settings.workspace_dir)
        reaper = DockerReaper(max_age_seconds=eff_settings.sandbox_timeout_seconds + 120)
        prod_store = self.store.get_production_store(eff_settings)
        global_deadline = time.monotonic() + float(eff_settings.max_global_runtime_seconds)

        try:
            deps = build_dependencies(eff_settings)
            lock_path = self.store.state_db_path(eff_settings)
            paused_set = {p.strip().lower() for p in eff_settings.paused_repos}

            for repo_name in target_repos:
                if session.cancel_event.is_set():
                    run.outcome = "CANCELLED"
                    run.outcome_detail = "Cancelled by operator"
                    run.status = "cancelled"
                    break

                if (global_deadline - time.monotonic()) < 15.0:
                    self._emit_log(
                        session,
                        "WARN",
                        "api.run_manager",
                        f"[{run.id}] Stopped before {repo_name}: MAX_GLOBAL_RUNTIME_SECONDS reached",
                    )
                    break

                if repo_name.strip().lower() in paused_set:
                    summary = AgentRunSummary(
                        repo_full_name=repo_name,
                        status="no_action",
                        reason="Repository is paused by PAUSED_REPOS.",
                        osv_status="not_applicable",
                        osv_detail="Repository paused.",
                    )
                    summaries.append(summary)
                    self._emit_log(session, "INFO", "api.run_manager", f"[{run.id}] Skipped paused repo {repo_name}")
                    continue

                quota = prod_store.check_quotas(
                    repo_full_name=repo_name,
                    max_prs_per_day=eff_settings.max_prs_per_run,
                    max_tokens_per_day=eff_settings.max_tokens_per_run,
                    max_prs_per_repo_per_day=eff_settings.max_prs_per_repo_per_day,
                    max_tasks_impl_per_repo_per_day=eff_settings.max_tasks_implemented_per_repo_per_day,
                )
                if not quota.allowed:
                    summary = AgentRunSummary(
                        repo_full_name=repo_name,
                        status="budget_exceeded",
                        reason=quota.reason,
                    )
                    summaries.append(summary)
                    self._emit_log(session, "WARN", "api.run_manager", f"[{run.id}] Quota exceeded for {repo_name}: {quota.reason}")
                    continue

                node_started = time.monotonic()

                def _on_node(node_name: str, update: dict[str, Any], merged: dict[str, Any]) -> None:
                    nonlocal node_started
                    elapsed = f"{max(0.1, time.monotonic() - node_started):.1f}s"
                    node_started = time.monotonic()
                    ui_id = _GRAPH_TO_UI_NODE.get(node_name)
                    if ui_id:
                        layout = next((item for item in UI_NODE_LAYOUT if item[0] == ui_id), None)
                        bar_start = layout[2] if layout else 0
                        bar_width = layout[3] if layout else 10
                        outcome = "PASS"
                        upd_status = str(update.get("status", ""))
                        if ui_id == "verify_sandbox":
                            outcome = "PASS" if update.get("sandbox_passed") else "FAIL"
                        elif ui_id == "scan_secrets":
                            outcome = "BLOCKED" if upd_status == "blocked_secret" else "PASS"
                        elif ui_id == "publish_or_stop":
                            if upd_status == "dry_run_passed":
                                outcome = "DRY-RUN"
                            elif upd_status == "pr_opened":
                                outcome = "DRAFT" if update.get("pr_draft") else "PASS"
                            elif upd_status in {"budget_exceeded", "error"}:
                                outcome = "BLOCKED"
                        elif upd_status in {"error", "budget_exceeded"}:
                            outcome = "FAIL"

                        node_state = NodeExecutionState(
                            outcome=outcome,  # type: ignore[arg-type]
                            duration=elapsed,
                            bar_start=bar_start,
                            bar_width=bar_width,
                            payload=_sanitize_payload(update),
                        )
                        run.node_states[ui_id] = node_state
                        session.publish(
                            "node",
                            {"run_id": run.id, "node_id": ui_id, **node_state.model_dump()},
                        )
                        self._emit_log(
                            session,
                            "ERROR" if outcome in {"FAIL", "BLOCKED"} else "INFO",
                            "src.agent.graph",
                            f"[{run.id}] {ui_id} -> {outcome} ({elapsed})",
                        )
                    elif node_name == "handle_failure":
                        fail_status = str(update.get("status", "error"))
                        fail_outcome = "BLOCKED" if fail_status == "blocked_secret" else "FAIL"
                        node_state = NodeExecutionState(
                            outcome=fail_outcome,  # type: ignore[arg-type]
                            duration=elapsed,
                            bar_start=91,
                            bar_width=6,
                            payload=_sanitize_payload(update),
                        )
                        run.node_states["publish_or_stop"] = node_state
                        session.publish(
                            "node",
                            {"run_id": run.id, "node_id": "publish_or_stop", **node_state.model_dump()},
                        )
                        self._emit_log(
                            session,
                            "WARN",
                            "src.agent.nodes",
                            f"[{run.id}] handle_failure -> {fail_status}: {update.get('reason', '')}",
                        )

                try:
                    healer.ensure_healthy(repo_name)
                    with repository_lock(
                        lock_path,
                        repo_name,
                        ttl_seconds=eff_settings.lock_ttl_seconds,
                    ) as repo_lock:
                        hb_stop = threading.Event()

                        def _hb() -> None:
                            while not hb_stop.wait(60.0):
                                if not repo_lock.renew(eff_settings.lock_ttl_seconds):
                                    break

                        hb_thread = threading.Thread(target=_hb, daemon=True)
                        hb_thread.start()
                        try:
                            summary, final_state = stream_repo_maintenance(
                                deps=deps,
                                repo_full_name=repo_name,
                                requested_task=req.task,
                                dry_run=req.dry_run,
                                inspect_only=req.inspect_only,
                                on_node_update=_on_node,
                                run_id=run.id,
                            )
                            last_state = dict(final_state)
                        finally:
                            hb_stop.set()
                            hb_thread.join(timeout=2.0)

                    pr_opened = 1 if (summary.status == "pr_opened" and not req.dry_run) else 0
                    task_impl = 1 if summary.status in {"pr_opened", "dry_run_passed"} else 0
                    prod_store.record_usage(
                        repo_full_name=repo_name,
                        tokens_delta=summary.tokens_spent,
                        tasks_evaluated_delta=1,
                        tasks_implemented_delta=task_impl,
                        prs_opened_delta=pr_opened,
                        update_global=prod_store.is_postgres,
                    )
                except TimeoutError as exc:
                    reaper.reap_for_run(run.id)
                    summary = AgentRunSummary(
                        repo_full_name=repo_name,
                        status="error",
                        reason=str(exc),
                    )
                except Exception as exc:  # noqa: BLE001
                    reaper.reap_for_run(run.id)
                    summary = AgentRunSummary(
                        repo_full_name=repo_name,
                        status="error",
                        reason=f"Repository processing failed safely: {exc}",
                    )

                summaries.append(summary)

                if not req.no_notify:
                    notifier.notify_run(summary)

                if req.propose_extractions and not session.cancel_event.is_set():
                    try:
                        repo_path = deps.git_ops.clone_or_refresh(repo_name)
                        prop_res = propose_module_extraction(
                            repo_full_name=repo_name,
                            repo_path=repo_path,
                            deps=deps,
                            dry_run=req.dry_run,
                        )
                        self._emit_log(
                            session,
                            "INFO",
                            "src.scaffolder.extractor",
                            f"[{run.id}] extraction={prop_res.repo_full_name} status={prop_res.status}",
                        )
                        if not req.no_notify:
                            notifier.notify_extraction_proposal(prop_res)
                    except Exception as exc:  # noqa: BLE001
                        self._emit_log(
                            session,
                            "WARN",
                            "src.scaffolder.extractor",
                            f"[{run.id}] extraction proposal failed safely: {exc}",
                        )

            if req.scaffold_ideas and eff_settings.ideas_repo and not session.cancel_event.is_set():
                try:
                    issues = deps.github_client.list_ai_ready_issues(
                        eff_settings.ideas_repo,
                        label=eff_settings.ideas_approved_label,
                    )
                    ideas: list[IdeaSpec] = parse_ideas_from_issues(
                        issues,
                        approved_label=eff_settings.ideas_approved_label,
                    )
                    ideas_md = deps.github_client.get_file_content(eff_settings.ideas_repo, "ideas.md")
                    if ideas_md:
                        ideas.extend(parse_ideas_markdown(ideas_md))
                    seen_names: set[str] = set()
                    for idea in ideas:
                        if idea.repo_name in seen_names:
                            continue
                        seen_names.add(idea.repo_name)
                        res = scaffold_idea_repo(
                            idea,
                            deps=deps,
                            ideas_repo=eff_settings.ideas_repo,
                            dry_run=req.dry_run,
                        )
                        self._emit_log(
                            session,
                            "INFO",
                            "src.scaffolder.templates",
                            f"[{run.id}] scaffold={res.idea_repo_name} status={res.status}",
                        )
                        if not req.no_notify:
                            notifier.notify_scaffold_result(res)
                except Exception as exc:  # noqa: BLE001
                    self._emit_log(
                        session,
                        "WARN",
                        "src.scaffolder.templates",
                        f"[{run.id}] scaffold_ideas failed safely: {exc}",
                    )

            # Finalize RunRecord
            primary = summaries[-1] if summaries else AgentRunSummary(
                repo_full_name=run.repo,
                status="no_action",
                reason="No repositories processed.",
            )
            if run.status != "cancelled":
                run.status = primary.status
                if primary.status == "pr_opened":
                    run.outcome = "DRAFT" if primary.draft else "PASS"
                    run.outcome_detail = f"{'Draft ' if primary.draft else ''}PR #{primary.pr_number or '?'}"
                    run.tier = "Tier 3 (Draft)" if primary.draft else "Tier 1 / Tier 2"
                elif primary.status == "dry_run_passed":
                    run.outcome = "DRY-RUN"
                    run.outcome_detail = "Dry-Run Passed"
                    run.tier = "Dry-Run"
                elif primary.status == "blocked_secret":
                    run.outcome = "BLOCKED"
                    run.outcome_detail = "Secret Scan Hit"
                    run.tier = "Blocked"
                elif primary.status in {"failed_verification", "error", "budget_exceeded"}:
                    run.outcome = "FAIL"
                    run.outcome_detail = primary.status.replace("_", " ").title()
                    run.tier = "Blocked"
                else:
                    run.outcome = "PASS"
                    run.outcome_detail = "Inspect Only" if req.inspect_only else "No Action"
                    run.tier = "Inspect" if req.inspect_only else "No-Op"

            run.repo = primary.repo_full_name
            run.branch = primary.branch_name or "—"
            run.pr_url = primary.pr_url
            run.pr_number = primary.pr_number
            run.tokens = sum(s.tokens_spent for s in summaries)
            run.osv_status = primary.osv_status  # type: ignore[assignment]
            run.osv_detail = primary.osv_detail or primary.reason
            run.context = _extract_context_inventory(str(last_state.get("repo_context", "")))
            diff_files, edits_count, diff_lines = _diff_from_changeset(last_state.get("changeset"))
            run.files = diff_files
            run.edits_count = edits_count
            run.diff_lines = diff_lines
            run.push_gate = _build_push_gate_matrix(
                repo=primary.repo_full_name,
                allowed_repos=eff_settings.repo_list,
                state=last_state,
                summary=primary,
                settings=eff_settings,
                dry_run=req.dry_run,
                inspect_only=req.inspect_only,
            )

            # Mark untouched nodes as SKIPPED
            for node_id, module, bar_start, _ in UI_NODE_LAYOUT:
                if node_id == "report_run":
                    report_state = NodeExecutionState(
                        outcome="PASS",
                        duration="0.2s",
                        bar_start=97,
                        bar_width=3,
                        payload={
                            "discord": "suppressed (--no-notify)" if req.no_notify else "evaluated",
                            "report_persisted": True,
                            "status": run.status,
                        },
                    )
                    run.node_states[node_id] = report_state
                    session.publish("node", {"run_id": run.id, "node_id": node_id, **report_state.model_dump()})
                elif run.node_states[node_id].outcome == "PENDING":
                    skipped = NodeExecutionState(
                        outcome="SKIPPED",
                        duration="0.0s",
                        bar_start=bar_start,
                        bar_width=0,
                        payload={"node": node_id, "module": module, "status": "skipped", "reason": primary.reason},
                    )
                    run.node_states[node_id] = skipped
                    session.publish("node", {"run_id": run.id, "node_id": node_id, **skipped.model_dump()})

            run.duration = f"{max(0.1, time.monotonic() - started):.1f}s"

            # Persist JSON & Markdown report
            json_report = json.dumps(
                {
                    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                    "run_id": run.id,
                    "results": [item.model_dump(mode="json") for item in summaries],
                },
                indent=2,
            )
            md_report = render_markdown_summary(
                summaries=summaries,
                prs_used=deps.budget_guard.prs_opened,
                max_prs=deps.budget_guard.max_prs,
                tokens_used=deps.budget_guard.tokens_spent,
                max_tokens=deps.budget_guard.max_tokens,
                dry_run=req.dry_run,
            )
            self.store.save_report(run.id, json_report, md_report)
            self.store.save_run(run)
        except Exception as exc:  # noqa: BLE001
            safe_err = redact_secrets(str(exc))
            _LOGGER.error("run_manager_worker_failed", extra={"run_id": run.id, "error": safe_err})
            run.outcome = "FAIL"
            run.outcome_detail = "Execution Error"
            run.status = "error"
            run.osv_detail = safe_err
            run.duration = f"{max(0.1, time.monotonic() - started):.1f}s"
            self.store.save_run(run)
            self._emit_log(session, "ERROR", "api.run_manager", f"[{run.id}] Run failed safely: {safe_err}")
        finally:
            if deps is not None:
                try:
                    deps.github_client.close()
                except Exception:  # noqa: BLE001
                    pass
            session.publish("done", {"run_id": run.id, "status": run.status, "run": run.model_dump()})
