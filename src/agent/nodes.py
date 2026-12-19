"""LangGraph node implementations and dependency bundle for Phase 4."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

from src.agent.dependencies import (
    OsvCheckResult,
    check_osv_with_status,
    format_dependency_report,
    scan_repo_dependencies,
)
from src.agent.file_ops import apply_file_edits, reset_working_tree
from src.agent.inspector import collect_repo_context
from src.agent.llm import StructuredLLMClient
from src.agent.schemas import CodeChangeSet, MaintenancePlan
from src.agent.state import AgentState
from src.config import Settings
from src.github_tools.client import GitHubClient
from src.github_tools.git_ops import GitWorkspaceManager
from src.github_tools.models import AutonomyTier, BudgetExceededError, GitHubToolError, TaskCategory
from src.github_tools.policy import resolve_autonomy_tier
from src.guards.budget import BudgetGuard
from src.guards.secret_scanner import has_secrets, scan_files
from src.logging_config import get_logger
from src.sandbox.detector import detect_project_profile
from src.sandbox.models import SandboxConfig, SandboxResult
from src.sandbox.runner import DockerSandboxRunner

_LOGGER = get_logger("agent.nodes")


@dataclass
class AgentDependencies:
    """Explicit runtime dependencies injected into LangGraph node closures."""

    settings: Settings
    budget_guard: BudgetGuard
    sandbox_runner: DockerSandboxRunner
    git_ops: GitWorkspaceManager
    github_client: GitHubClient
    llm_client: StructuredLLMClient


def _build_planner_prompts(
    repo_full_name: str,
    requested_task: str,
    repo_context: str,
) -> tuple[str, str]:
    system_prompt = (
        "You are a cautious repository maintainer. Plan ONLY a safe, minimal maintenance "
        "change from the approved existing categories. "
        "When task_category is 'issue_to_code', you MUST set issue_number to an open ai-ready issue. "
        "If no safe, worthwhile improvement is evident, set should_act=false."
    )
    task_instruction = (
        "Choose among 'docs_sync', 'tests_hygiene', 'dependency_update', and 'issue_to_code'."
        if requested_task == "auto"
        else f"Restrict task_category strictly to '{requested_task}'."
    )
    user_prompt = (
        f"Repository: {repo_full_name}\n"
        f"Task preference: {task_instruction}\n\n"
        f"{repo_context}"
    )
    return system_prompt, user_prompt


def _build_coder_prompts(
    repo_full_name: str,
    plan: dict[str, Any],
    repo_context: str,
    last_error_feedback: str,
    attempt: int,
) -> tuple[str, str]:
    system_prompt = (
        "You are a senior software engineer generating minimal, deterministic file edits. "
        "Return a valid CodeChangeSet with action 'create' or 'update' only, and keep "
        "commit_message as a single-line subject of at most 72 characters. "
        "For action 'update', provide the complete updated file content (never partial snippets). "
        "Never include secrets, tokens, or edits to .github/workflows/ or .git/."
    )
    feedback_section = (
        f"\n### Previous Attempt Feedback (Fix These Errors)\n{last_error_feedback}\n"
        if last_error_feedback
        else ""
    )
    user_prompt = (
        f"Repository: {repo_full_name}\n"
        f"Attempt: {attempt}\n"
        f"Task Category: {plan['task_category']}\n"
        f"Title: {plan['title']}\n"
        f"Rationale: {plan['rationale']}\n"
        f"Target Files: {', '.join(plan.get('target_files', []))}\n"
        f"{feedback_section}\n"
        f"{repo_context}"
    )
    return system_prompt, user_prompt


def _format_sandbox_failure(results: list[SandboxResult]) -> str:
    failed = [res for res in results if not res.passed]
    if not failed:
        return "Verification suite returned no passing results."
    last = failed[-1]
    cmd = " ".join(last.command)
    stdout_tail = last.stdout[-1200:] if last.stdout else ""
    stderr_tail = last.stderr[-1200:] if last.stderr else ""
    return (
        f"Command `{cmd}` failed (exit_code={last.exit_code}, timed_out={last.timed_out}).\n"
        f"STDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
    )


def create_agent_nodes(
    deps: AgentDependencies,
) -> dict[str, Callable[[AgentState], dict[str, Any]]]:
    """Create all LangGraph node callables bound to `deps`."""

    def inspect_repo(state: AgentState) -> dict[str, Any]:
        repo_full_name = state["repo_full_name"]

        try:
            metadata = deps.github_client.get_repo_metadata(repo_full_name)
            commits = deps.github_client.get_recent_commits(repo_full_name, limit=10)
            issues = deps.github_client.list_ai_ready_issues(
                repo_full_name,
                label=deps.settings.ai_ready_label,
            )[: max(1, deps.settings.max_tasks_evaluated_per_repo)]
            repo_path = deps.git_ops.clone_or_refresh(
                repo_full_name,
                base_branch=metadata.default_branch,
            )
            profile = detect_project_profile(
                repo_path,
                python_image=deps.settings.sandbox_python_image,
                node_image=deps.settings.sandbox_node_image,
            )
            if profile.ecosystem == "unknown":
                return {
                    "repo_path": str(repo_path),
                    "base_branch": metadata.default_branch,
                    "status": "no_action",
                    "reason": "Unsupported repo stack without verifiable checks",
                    "audit_log": ["inspect_repo: unknown ecosystem -> no_action"],
                }

            commands = list(profile.verification_commands)
            if not commands:
                if profile.ecosystem == "python":
                    commands = [["python", "-m", "compileall", "-q", "."]]
                elif profile.ecosystem == "node":
                    pkg_targets = [
                        f for f in profile.detected_files if f.endswith("package.json")
                    ] or ["package.json"]
                    commands = [
                        [
                            "node",
                            "-e",
                            f"JSON.parse(require('fs').readFileSync({json.dumps(pkg)}, 'utf8'))",
                        ]
                        for pkg in pkg_targets
                    ]

            dep_specs = scan_repo_dependencies(repo_path)
            if deps.settings.enable_osv_check:
                osv_result = check_osv_with_status(dep_specs)
            else:
                osv_result = OsvCheckResult(
                    findings=[],
                    status="disabled",
                    detail="OSV dependency advisory lookup disabled (ENABLE_OSV_CHECK=false).",
                )
            vuln_findings = osv_result.findings
            dep_report = format_dependency_report(
                dep_specs,
                vuln_findings,
                osv_status=osv_result.status,
                osv_detail=osv_result.detail,
            )
            repo_context = collect_repo_context(
                repo_path,
                commits,
                ai_ready_issues=issues,
                dependency_report=dep_report,
            )
        except BudgetExceededError as exc:
            return {
                "status": "budget_exceeded",
                "reason": str(exc),
                "audit_log": [f"inspect_repo: budget exceeded ({exc})"],
            }
        except (GitHubToolError, Exception) as exc:  # noqa: BLE001
            _LOGGER.error(
                "inspect_repo_failed",
                extra={"repo": repo_full_name, "error": str(exc)},
            )
            return {
                "status": "error",
                "reason": str(exc),
                "audit_log": [f"inspect_repo: error ({exc})"],
            }

        return {
            "repo_path": str(repo_path),
            "base_branch": metadata.default_branch,
            "project_image": profile.default_image,
            "verification_commands": commands,
            "repo_context": repo_context,
            "ai_ready_issues": [
                {"number": i.number, "title": i.title, "html_url": i.html_url}
                for i in issues
            ],
            "dependency_findings": [asdict(f) for f in vuln_findings],
            "has_dependency_manifests": bool(dep_specs),
            "osv_status": osv_result.status,
            "osv_detail": osv_result.detail,
            "status": "no_action" if state.get("inspect_only", False) else "ready",
            "reason": (
                "Inspection completed; implementation skipped by --inspect-only."
                if state.get("inspect_only", False)
                else ""
            ),
            "audit_log": [
                f"inspect_repo: ecosystem={profile.ecosystem}, commands={len(commands)}, "
                f"ai_ready_issues={len(issues)}, vulns={len(vuln_findings)}"
            ],
        }

    def plan_task(state: AgentState) -> dict[str, Any]:
        repo_full_name = state["repo_full_name"]
        requested_task = state.get("requested_task", "auto")
        ai_ready_issues = state.get("ai_ready_issues", [])

        if requested_task == "issue_to_code" and not ai_ready_issues:
            return {
                "status": "no_action",
                "reason": "No open ai-ready issues found for issue_to_code.",
                "audit_log": ["plan_task: no ai-ready issues -> no_action"],
            }
        if (
            requested_task == "dependency_update"
            and not state.get("has_dependency_manifests", False)
            and not state.get("dependency_findings", [])
        ):
            return {
                "status": "no_action",
                "reason": "No dependency manifests or advisories found.",
                "audit_log": ["plan_task: no dependency manifests -> no_action"],
            }

        system_prompt, user_prompt = _build_planner_prompts(
            repo_full_name,
            requested_task,
            state.get("repo_context", ""),
        )

        try:
            plan, tokens = deps.llm_client.invoke_structured(
                system_prompt,
                user_prompt,
                MaintenancePlan,
            )
        except BudgetExceededError as exc:
            return {
                "status": "budget_exceeded",
                "reason": str(exc),
                "audit_log": [f"plan_task: budget exceeded ({exc})"],
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "error",
                "reason": f"Planning failed: {exc}",
                "audit_log": [f"plan_task: error ({exc})"],
            }

        total_tokens = state.get("tokens_spent", 0) + tokens
        if not plan.should_act:
            reason = plan.skip_reason or "Planner determined no maintenance action needed."
            return {
                "plan": plan.model_dump(),
                "tokens_spent": total_tokens,
                "status": "no_action",
                "reason": reason,
                "audit_log": [f"plan_task: should_act=False ({reason})"],
            }

        if plan.task_category == "issue_to_code":
            valid_issue_nums = {int(item["number"]) for item in ai_ready_issues}
            if plan.issue_number is None or plan.issue_number not in valid_issue_nums:
                return {
                    "plan": plan.model_dump(),
                    "tokens_spent": total_tokens,
                    "status": "no_action",
                    "reason": "Planned issue_number does not match any open ai-ready issue.",
                    "audit_log": ["plan_task: invalid issue_number -> no_action"],
                }

        return {
            "plan": plan.model_dump(),
            "tokens_spent": total_tokens,
            "status": "planned",
            "audit_log": [
                f"plan_task: category={plan.task_category}, slug={plan.task_slug}"
            ],
        }

    def prepare_branch(state: AgentState) -> dict[str, Any]:
        plan = state["plan"] or {}
        repo_path = Path(state["repo_path"])
        base_branch = state["base_branch"]
        branch_name = deps.git_ops.create_feature_branch(
            repo_path=repo_path,
            task_slug=str(plan.get("task_slug", "maintenance")),
            base_branch=base_branch,
        )
        return {
            "branch_name": branch_name,
            "attempt": 0,
            "last_error_feedback": "",
            "audit_log": [f"prepare_branch: created {branch_name}"],
        }

    def generate_changes(state: AgentState) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0)) + 1
        repo_path = Path(state["repo_path"])
        plan = state["plan"] or {}

        if not state.get("dry_run", False) and not deps.budget_guard.can_open_pr():
            return {
                "attempt": attempt,
                "status": "budget_exceeded",
                "reason": "PR budget exhausted before generating or publishing changes.",
                "audit_log": [f"generate_changes(attempt={attempt}): PR budget exhausted"],
            }

        if attempt > 1:
            reset_working_tree(repo_path)

        system_prompt, user_prompt = _build_coder_prompts(
            repo_full_name=state["repo_full_name"],
            plan=plan,
            repo_context=state.get("repo_context", ""),
            last_error_feedback=state.get("last_error_feedback", ""),
            attempt=attempt,
        )

        try:
            changeset, tokens = deps.llm_client.invoke_structured(
                system_prompt,
                user_prompt,
                CodeChangeSet,
            )
        except BudgetExceededError as exc:
            return {
                "attempt": attempt,
                "status": "budget_exceeded",
                "reason": str(exc),
                "audit_log": [f"generate_changes(attempt={attempt}): budget exceeded ({exc})"],
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "attempt": attempt,
                "status": "error",
                "reason": f"Code generation failed: {exc}",
                "audit_log": [f"generate_changes(attempt={attempt}): error ({exc})"],
            }

        total_tokens = state.get("tokens_spent", 0) + tokens
        try:
            modified_files = apply_file_edits(repo_path, changeset.edits)
        except (ValueError, FileNotFoundError) as exc:
            feedback = f"Invalid file edit rejected: {exc}"
            return {
                "attempt": attempt,
                "tokens_spent": total_tokens,
                "changeset": None,
                "sandbox_passed": False,
                "last_error_feedback": feedback,
                "status": "edit_error",
                "reason": feedback,
                "audit_log": [f"generate_changes(attempt={attempt}): {feedback}"],
            }

        return {
            "attempt": attempt,
            "tokens_spent": total_tokens,
            "changeset": changeset.model_dump(),
            "last_error_feedback": "",
            "status": "edited",
            "audit_log": [
                f"generate_changes(attempt={attempt}): modified {len(modified_files)} file(s)"
            ],
        }

    def run_sandbox(state: AgentState) -> dict[str, Any]:
        repo_path = Path(state["repo_path"])
        image = state["project_image"]
        commands = state["verification_commands"]
        options = SandboxConfig.from_settings(deps.settings).to_run_options(
            read_only_workspace=True,
            run_id=state.get("run_id"),
        )

        try:
            results = deps.sandbox_runner.run_verification_suite(
                workspace_path=repo_path,
                image=image,
                commands=commands,
                options=options,
            )
        except Exception as exc:  # noqa: BLE001
            feedback = f"Sandbox execution error: {exc}"
            return {
                "sandbox_results": [],
                "sandbox_passed": False,
                "last_error_feedback": feedback,
                "reason": feedback,
                "audit_log": [f"run_sandbox: error ({exc})"],
            }

        serialized = [{**asdict(res), "passed": res.passed} for res in results]
        passed = bool(results) and all(res.passed for res in results)
        feedback = "" if passed else _format_sandbox_failure(results)

        return {
            "sandbox_results": serialized,
            "sandbox_passed": passed,
            "last_error_feedback": feedback,
            "reason": "" if passed else feedback,
            "audit_log": [
                f"run_sandbox: passed={passed} ({len(results)} command(s) ran)"
            ],
        }

    def secret_scan(state: AgentState) -> dict[str, Any]:
        repo_path = Path(state["repo_path"])
        changed = deps.git_ops.get_changed_files(repo_path)
        findings = scan_files(repo_path, changed)

        if has_secrets(findings):
            serialized = [
                {
                    "rule_id": item.rule_id,
                    "file_path": item.file_path,
                    "line_number": item.line_number,
                }
                for item in findings
            ]
            reset_working_tree(repo_path)
            return {
                "secret_findings": serialized,
                "status": "blocked_secret",
                "reason": f"Secret scanner blocked run ({len(serialized)} finding(s)).",
                "audit_log": [f"secret_scan: blocked ({len(serialized)} finding(s))"],
            }

        return {
            "secret_findings": [],
            "status": "secret_scan_clean",
            "audit_log": ["secret_scan: clean"],
        }

    def publish_pr(state: AgentState) -> dict[str, Any]:
        repo_full_name = state["repo_full_name"]
        repo_path = Path(state["repo_path"])
        branch_name = state["branch_name"]
        base_branch = state["base_branch"]
        plan = state["plan"] or {}
        changeset = state["changeset"] or {}

        task_category = TaskCategory(plan["task_category"])
        diff_stats = deps.git_ops.get_diff_stats(repo_path)
        tier = resolve_autonomy_tier(
            task_category=task_category,
            diff_stats=diff_stats,
            tier2_max_diff_lines=int(
                state.get("tier2_max_diff_lines", deps.settings.tier2_max_diff_lines)
            ),
        )

        if state.get("dry_run", False):
            _LOGGER.info(
                "dry_run_publish_skipped",
                extra={
                    "repo": repo_full_name,
                    "branch": branch_name,
                    "tier": tier.value,
                    "files": diff_stats.files,
                },
            )
            return {
                "status": "dry_run_passed",
                "pr_draft": tier == AutonomyTier.TIER_3_HUMAN_APPROVAL,
                "reason": f"Dry-run verification passed (would open {tier.value} PR on {branch_name}).",
                "audit_log": [f"publish_pr: dry_run_passed (tier={tier.value})"],
            }

        sandbox_models = [
            SandboxResult(
                command=item["command"],
                image=item["image"],
                exit_code=int(item["exit_code"]),
                stdout=str(item["stdout"]),
                stderr=str(item["stderr"]),
                duration_seconds=float(item["duration_seconds"]),
                timed_out=bool(item.get("timed_out", False)),
                truncated=bool(item.get("truncated", False)),
            )
            for item in state.get("sandbox_results", [])
        ]

        try:
            deps.git_ops.commit_and_push(
                repo_full_name=repo_full_name,
                repo_path=repo_path,
                branch_name=branch_name,
                base_branch=base_branch,
                commit_message=str(changeset["commit_message"]),
                sandbox_results=sandbox_models,
                push=True,
            )
            issue_number = plan.get("issue_number")
            raw_body = str(plan.get("pr_summary", plan.get("rationale", "")))
            pr_body = (
                f"Closes #{issue_number}\n\n{raw_body}"
                if issue_number is not None
                else raw_body
            )
            pr_result = deps.github_client.open_pull_request(
                repo_full_name=repo_full_name,
                title=str(plan["title"]),
                body=pr_body,
                head_branch=branch_name,
                base_branch=base_branch,
                tier=tier,
                task_category=task_category,
                sandbox_results=sandbox_models,
            )
            if pr_result.created and issue_number is not None:
                deps.github_client.comment_on_issue(
                    repo_full_name,
                    int(issue_number),
                    f"Opened Draft PR #{pr_result.number} ({pr_result.url}) to address this issue.",
                )
            if tier == AutonomyTier.TIER_2_AUTO_MERGE and state.get("auto_merge_tier_2", False):
                deps.github_client.try_auto_merge_pr(
                    repo_full_name=repo_full_name,
                    pr_number=pr_result.number,
                    tier=tier,
                    auto_merge_enabled=True,
                    max_ci_monitor_seconds=deps.settings.max_ci_monitor_seconds,
                )
        except BudgetExceededError as exc:
            return {
                "status": "budget_exceeded",
                "reason": str(exc),
                "audit_log": [f"publish_pr: budget exceeded ({exc})"],
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "error",
                "reason": f"Failed to commit/push/open PR: {exc}",
                "audit_log": [f"publish_pr: error ({exc})"],
            }

        return {
            "status": "pr_opened",
            "pr_url": pr_result.url,
            "pr_number": pr_result.number,
            "pr_draft": pr_result.draft,
            "reason": "Pull request opened successfully.",
            "audit_log": [f"publish_pr: opened PR #{pr_result.number}"],
        }

    def handle_failure(state: AgentState) -> dict[str, Any]:
        repo_path_str = state.get("repo_path")
        if repo_path_str:
            repo_path = Path(repo_path_str)
            if (repo_path / ".git").exists():
                try:
                    reset_working_tree(repo_path)
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.warning(
                        "handle_failure_reset_failed",
                        extra={"repo": state.get("repo_full_name"), "error": str(exc)},
                    )

        current_status = state.get("status", "")
        if current_status in {"blocked_secret", "budget_exceeded"}:
            final_status = current_status
        elif current_status == "error":
            final_status = "error"
        else:
            final_status = "failed_verification"

        reason = state.get("reason") or state.get("last_error_feedback") or "Run failed."
        _LOGGER.warning(
            "agent_run_failed",
            extra={
                "repo": state.get("repo_full_name"),
                "status": final_status,
                "reason": reason,
            },
        )
        return {
            "status": final_status,
            "reason": reason,
            "audit_log": [f"handle_failure: status={final_status}"],
        }

    return {
        "inspect_repo": inspect_repo,
        "plan_task": plan_task,
        "prepare_branch": prepare_branch,
        "generate_changes": generate_changes,
        "run_sandbox": run_sandbox,
        "secret_scan": secret_scan,
        "publish_pr": publish_pr,
        "handle_failure": handle_failure,
    }
