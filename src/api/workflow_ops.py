"""Read and update `.github/workflows/agent_cron.yml` schedule and permissions safely."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from src.api.github_ops import detect_origin_repo
from src.api.schemas import (
    PatchWorkflowRequest,
    WorkflowPermissionsConfig,
    WorkflowScheduleResponse,
)
from src.api.state_store import ControlPlaneStore

_WORKFLOW_REL = Path(".github") / "workflows" / "agent_cron.yml"


def _parse_cron_utc(cron_expr: str) -> tuple[int, int]:
    parts = cron_expr.strip().split()
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        minute = max(0, min(59, int(parts[0])))
        hour = max(0, min(23, int(parts[1])))
        return hour, minute
    return 3, 0


def read_workflow_config(store: ControlPlaneStore) -> WorkflowScheduleResponse:
    """Inspect `.github/workflows/agent_cron.yml` and local branch readiness."""
    wf_path = store.root_dir / _WORKFLOW_REL
    git_snap = store.read_git_snapshot()
    origin_repo = detect_origin_repo(store.root_dir)
    current_branch = git_snap.branch
    on_default = current_branch in {"main", "master"}

    notes: list[str] = []
    if not on_default:
        notes.append(
            f"Local branch is '{current_branch or 'unknown'}'. GitHub Actions daily `schedule:` triggers ONLY run from the default branch (`main`)."
        )
    notes.append(
        "Daily automatic runs happen on GitHub Actions servers even when your laptop is off, once merged to `main` with `GEMINI_API_KEY` (and optional backups) + `OPTED_IN_REPOS` set."
    )
    notes.append(
        "For repositories other than the workflow repo itself, set secret `AGENT_GITHUB_TOKEN` (PAT with repo contents/pull-requests/issues access); default `github.token` only accesses its own repository."
    )

    if not wf_path.is_file():
        return WorkflowScheduleResponse(
            exists=False,
            current_branch=current_branch,
            on_default_branch=on_default,
            origin_repo=origin_repo,
            cloud_readiness_notes=notes,
        )

    doc: dict[str, Any] = yaml.safe_load(wf_path.read_text(encoding="utf-8")) or {}
    on_block = doc.get("on") or doc.get(True) or {}
    schedules = on_block.get("schedule") or []
    cron_expr = "0 3 * * *"
    if isinstance(schedules, list) and schedules and isinstance(schedules[0], dict):
        cron_expr = str(schedules[0].get("cron", "0 3 * * *"))
    utc_hour, utc_minute = _parse_cron_utc(cron_expr)

    perms_raw = doc.get("permissions") or {}
    perms = WorkflowPermissionsConfig(
        contents="read" if perms_raw.get("contents") == "read" else "write",
        pull_requests="read" if perms_raw.get("pull-requests") == "read" else "write",
        issues="read" if perms_raw.get("issues") == "read" else "write",
    )

    jobs_block = doc.get("jobs") or {}
    maintain_job = jobs_block.get("maintain") or {}
    timeout_minutes = int(maintain_job.get("timeout-minutes", 30))

    dispatch_inputs = (on_block.get("workflow_dispatch") or {}).get("inputs") or {}
    dry_run_input = dispatch_inputs.get("dry_run") or {}
    manual_default_dry_run = bool(dry_run_input.get("default", True))

    steps = maintain_job.get("steps") or []
    scheduled_dry_run = False
    for step in steps:
        if isinstance(step, dict) and isinstance(step.get("env"), dict):
            raw_sched = str(step["env"].get("INPUT_SCHEDULED_DRY_RUN", ""))
            if "'true'" in raw_sched:
                scheduled_dry_run = True

    return WorkflowScheduleResponse(
        exists=True,
        cron=cron_expr,
        utc_hour=utc_hour,
        utc_minute=utc_minute,
        permissions=perms,
        timeout_minutes=timeout_minutes,
        manual_default_dry_run=manual_default_dry_run,
        scheduled_dry_run=scheduled_dry_run,
        current_branch=current_branch,
        on_default_branch=on_default,
        origin_repo=origin_repo,
        cloud_readiness_notes=notes,
    )


def update_workflow_config(
    store: ControlPlaneStore,
    req: PatchWorkflowRequest,
) -> WorkflowScheduleResponse:
    """Update daily cron time, permissions, timeout, and dry-run defaults in `.github/workflows/agent_cron.yml`."""
    wf_path = store.root_dir / _WORKFLOW_REL
    if not wf_path.is_file():
        raise FileNotFoundError(f"Workflow file not found at {_WORKFLOW_REL}")

    text = wf_path.read_text(encoding="utf-8")
    new_cron = f"{req.utc_minute} {req.utc_hour} * * *"

    text, cron_subs = re.subn(
        r'(-\s+cron:\s*["\'])[^"\']+(["\'])',
        rf"\g<1>{new_cron}\g<2>",
        text,
        count=1,
    )
    if cron_subs == 0:
        raise ValueError("Could not locate `schedule: - cron:` line in agent_cron.yml.")

    perms_block = (
        "permissions:\n"
        f"  contents: {req.permissions.contents}\n"
        f"  pull-requests: {req.permissions.pull_requests}\n"
        f"  issues: {req.permissions.issues}\n"
    )
    text, perm_subs = re.subn(
        r"permissions:\s*\n(?:\s+[a-z-]+:\s+(?:read|write)\s*\n)+",
        perms_block,
        text,
        count=1,
    )
    if perm_subs == 0:
        raise ValueError("Could not locate `permissions:` block in agent_cron.yml.")

    text = re.subn(
        r"(timeout-minutes:\s*)\d+",
        rf"\g<1>{req.timeout_minutes}",
        text,
        count=1,
    )[0]

    manual_str = "true" if req.manual_default_dry_run else "false"
    text = re.subn(
        r"(dry_run:\s*\n\s+description:.*\n\s+required:.*\n\s+default:\s*)(?:true|false)",
        rf"\g<1>{manual_str}",
        text,
        count=1,
    )[0]

    sched_default = "true" if req.scheduled_dry_run else "false"
    text = re.subn(
        r"(INPUT_SCHEDULED_DRY_RUN:\s*\$\{\{\s*vars\.SCHEDULED_DRY_RUN\s*\|\|\s*')(?:true|false)('\s*\}\})",
        rf"\g<1>{sched_default}\g<2>",
        text,
        count=1,
    )[0]

    # Validate resulting YAML parses cleanly before returning
    yaml.safe_load(text)
    wf_path.write_text(text, encoding="utf-8")
    return read_workflow_config(store)
