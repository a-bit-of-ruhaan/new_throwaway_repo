"""LangGraph state definition for the Autonomous GitHub Repo Maintainer agent."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict


class AgentState(TypedDict, total=False):
    """Typed state flowing across LangGraph nodes for a single repository run."""

    repo_full_name: str
    requested_task: Literal[
        "auto",
        "docs_sync",
        "tests_hygiene",
        "dependency_update",
        "issue_to_code",
    ]
    dry_run: bool
    inspect_only: bool
    max_retries: int
    auto_merge_tier_2: bool
    tier2_max_diff_lines: int
    repo_path: str
    base_branch: str
    branch_name: str
    project_image: str
    verification_commands: list[list[str]]
    repo_context: str
    ai_ready_issues: list[dict[str, Any]]
    dependency_findings: list[dict[str, Any]]
    has_dependency_manifests: bool
    plan: dict[str, Any] | None
    changeset: dict[str, Any] | None
    attempt: int
    sandbox_results: list[dict[str, Any]]
    sandbox_passed: bool
    last_error_feedback: str
    secret_findings: list[dict[str, Any]]
    pr_url: str | None
    pr_number: int | None
    pr_draft: bool | None
    tokens_spent: int
    status: str
    reason: str
    audit_log: Annotated[list[str], operator.add]
    run_id: str
    task_id: str
    commit_sha: str
    risk_tier: str
    ci_status: str
    budget_reservation: dict[str, Any]
    started_at_utc: str
    finished_at_utc: str
    osv_status: str
    osv_detail: str
