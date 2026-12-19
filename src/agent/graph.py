"""LangGraph StateGraph assembly and execution entry point (Phase 4)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from src.agent.nodes import AgentDependencies, create_agent_nodes
from src.agent.schemas import AgentRunSummary
from src.agent.state import AgentState


def _route_after_inspect(state: AgentState) -> str:
    if state.get("inspect_only", False):
        return END
    return "plan_task" if state.get("status") == "ready" else END


def _route_after_plan(state: AgentState) -> str:
    plan = state.get("plan") or {}
    if state.get("status") == "planned" and bool(plan.get("should_act")):
        return "prepare_branch"
    return END


def _route_after_generate(state: AgentState) -> str:
    status = state.get("status")
    if status == "budget_exceeded":
        return END
    if status == "edited":
        return "run_sandbox"
    if status == "error":
        return "handle_failure"
    if int(state.get("attempt", 0)) < int(state.get("max_retries", 3)):
        return "generate_changes"
    return "handle_failure"


def _route_after_sandbox(state: AgentState) -> str:
    if state.get("sandbox_passed"):
        return "secret_scan"
    if int(state.get("attempt", 0)) < int(state.get("max_retries", 3)):
        return "generate_changes"
    return "handle_failure"


def _route_after_secret_scan(state: AgentState) -> str:
    if state.get("status") == "blocked_secret" or state.get("secret_findings"):
        return "handle_failure"
    return "publish_pr"


def build_maintainer_graph(deps: AgentDependencies) -> Any:
    """Build and compile the stateful LangGraph maintenance workflow."""
    nodes = create_agent_nodes(deps)
    graph = StateGraph(AgentState)

    for name, fn in nodes.items():
        graph.add_node(name, fn)

    graph.add_edge(START, "inspect_repo")
    graph.add_conditional_edges(
        "inspect_repo",
        _route_after_inspect,
        {"plan_task": "plan_task", END: END},
    )
    graph.add_conditional_edges(
        "plan_task",
        _route_after_plan,
        {"prepare_branch": "prepare_branch", END: END},
    )
    graph.add_edge("prepare_branch", "generate_changes")
    graph.add_conditional_edges(
        "generate_changes",
        _route_after_generate,
        {
            "run_sandbox": "run_sandbox",
            "generate_changes": "generate_changes",
            "handle_failure": "handle_failure",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "run_sandbox",
        _route_after_sandbox,
        {
            "secret_scan": "secret_scan",
            "generate_changes": "generate_changes",
            "handle_failure": "handle_failure",
        },
    )
    graph.add_conditional_edges(
        "secret_scan",
        _route_after_secret_scan,
        {"publish_pr": "publish_pr", "handle_failure": "handle_failure"},
    )
    graph.add_edge("publish_pr", END)
    graph.add_edge("handle_failure", END)

    return graph.compile()


def _build_initial_state(
    deps: AgentDependencies,
    repo_full_name: str,
    requested_task: Literal[
        "auto",
        "docs_sync",
        "tests_hygiene",
        "dependency_update",
        "issue_to_code",
    ],
    dry_run: bool,
    inspect_only: bool,
    run_id: str | None = None,
) -> AgentState:
    state: AgentState = {
        "repo_full_name": repo_full_name,
        "requested_task": requested_task,
        "dry_run": dry_run,
        "inspect_only": inspect_only,
        "max_retries": deps.settings.agent_max_retries,
        "auto_merge_tier_2": deps.settings.auto_merge_tier_2,
        "tier2_max_diff_lines": deps.settings.tier2_max_diff_lines,
        "attempt": 0,
        "tokens_spent": 0,
        "sandbox_results": [],
        "sandbox_passed": False,
        "secret_findings": [],
        "last_error_feedback": "",
        "audit_log": [],
        "osv_status": "unknown",
        "osv_detail": "",
    }
    if run_id:
        state["run_id"] = run_id
    return state


def _summary_from_state(repo_full_name: str, final_state: AgentState) -> AgentRunSummary:
    plan = final_state.get("plan") or {}
    return AgentRunSummary(
        repo_full_name=repo_full_name,
        status=final_state.get("status", "error"),
        task_category=plan.get("task_category"),
        issue_number=plan.get("issue_number"),
        branch_name=final_state.get("branch_name"),
        pr_url=final_state.get("pr_url"),
        pr_number=final_state.get("pr_number"),
        draft=final_state.get("pr_draft"),
        attempts=int(final_state.get("attempt", 0)),
        tokens_spent=int(final_state.get("tokens_spent", 0)),
        reason=str(final_state.get("reason", "")),
        audit_log=list(final_state.get("audit_log", [])),
        osv_status=str(final_state.get("osv_status", "unknown")),
        osv_detail=str(final_state.get("osv_detail", "")),
    )


def run_repo_maintenance(
    deps: AgentDependencies,
    repo_full_name: str,
    requested_task: Literal[
        "auto",
        "docs_sync",
        "tests_hygiene",
        "dependency_update",
        "issue_to_code",
    ] = "auto",
    dry_run: bool = False,
    inspect_only: bool = False,
    run_id: str | None = None,
) -> AgentRunSummary:
    """Execute the compiled LangGraph maintenance workflow for `repo_full_name`."""
    app = build_maintainer_graph(deps)
    initial_state = _build_initial_state(
        deps=deps,
        repo_full_name=repo_full_name,
        requested_task=requested_task,
        dry_run=dry_run,
        inspect_only=inspect_only,
        run_id=run_id,
    )
    final_state: AgentState = app.invoke(initial_state)
    return _summary_from_state(repo_full_name, final_state)


def stream_repo_maintenance(
    deps: AgentDependencies,
    repo_full_name: str,
    requested_task: Literal[
        "auto",
        "docs_sync",
        "tests_hygiene",
        "dependency_update",
        "issue_to_code",
    ] = "auto",
    dry_run: bool = False,
    inspect_only: bool = False,
    on_node_update: Callable[[str, dict[str, Any], AgentState], None] | None = None,
    run_id: str | None = None,
) -> tuple[AgentRunSummary, AgentState]:
    """Stream node-by-node LangGraph execution and return `(summary, final_state)`."""
    app = build_maintainer_graph(deps)
    merged_state: AgentState = _build_initial_state(
        deps=deps,
        repo_full_name=repo_full_name,
        requested_task=requested_task,
        dry_run=dry_run,
        inspect_only=inspect_only,
        run_id=run_id,
    )
    for chunk in app.stream(merged_state, stream_mode="updates"):
        if not isinstance(chunk, dict):
            continue
        for node_name, update in chunk.items():
            if isinstance(update, dict):
                for key, val in update.items():
                    if key == "audit_log" and isinstance(val, list):
                        merged_state["audit_log"] = list(merged_state.get("audit_log", [])) + val
                    else:
                        merged_state[key] = val  # type: ignore[literal-required]
                if on_node_update is not None:
                    on_node_update(node_name, update, merged_state)
    return _summary_from_state(repo_full_name, merged_state), merged_state
