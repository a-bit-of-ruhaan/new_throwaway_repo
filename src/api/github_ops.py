"""GitHub REST helpers for account repository discovery, token inspection, and Actions sync."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Literal

import httpx

from src.api.schemas import (
    GitHubAccountRepo,
    GitHubRepoPermissions,
    GitHubReposResponse,
    GitHubSyncResponse,
    GitHubSyncResultItem,
    GitHubTokenInfoResponse,
    RepoLockInfo,
)
from src.config import Settings
from src.logging_config import get_logger, redact_secrets

_LOGGER = get_logger("api.github_ops")
_GITHUB_API = "https://api.github.com"
_GITHUB_REMOTE_RE = re.compile(
    r"(?:https?://(?:[^@/\s]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


def _classify_token(token: str | None) -> Literal["missing", "classic_pat", "fine_grained_pat", "other"]:
    if not token or not token.strip():
        return "missing"
    cleaned = token.strip()
    if cleaned.startswith("github_pat_"):
        return "fine_grained_pat"
    if cleaned.startswith("ghp_"):
        return "classic_pat"
    return "other"


def _github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token.strip()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "autonomous-github-repo-maintainer/0.2.0",
    }


def _parse_scopes(headers: httpx.Headers) -> list[str]:
    raw = headers.get("x-oauth-scopes", "")
    return [s.strip() for s in raw.split(",") if s.strip()]


def _parse_int_header(headers: httpx.Headers, key: str) -> int | None:
    val = headers.get(key)
    if val is not None and val.isdigit():
        return int(val)
    return None


def _next_link(headers: httpx.Headers) -> str | None:
    link = headers.get("link", "")
    for part in link.split(","):
        if 'rel="next"' in part:
            m = re.search(r"<([^>]+)>", part)
            if m:
                return m.group(1)
    return None


def detect_origin_repo(root_dir: Path) -> str | None:
    """Safely parse `owner/repo` from local `git remote get-url origin`."""
    if not (root_dir / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=root_dir,
            capture_output=True,
            text=True,
            timeout=3,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            return None
        url = proc.stdout.strip()
        match = _GITHUB_REMOTE_RE.search(url)
        return match.group(1) if match else None
    except Exception:  # noqa: BLE001
        return None


def fetch_token_info(
    token: str | None,
    http_client: httpx.Client | None = None,
) -> GitHubTokenInfoResponse:
    """Inspect configured GITHUB_TOKEN validity, login, scopes, and rate limit without exposing the token."""
    kind = _classify_token(token)
    if not token or not token.strip():
        return GitHubTokenInfoResponse(
            configured=False,
            valid=False,
            token_kind="missing",
            error="GITHUB_TOKEN is not configured in .env or environment.",
        )

    headers = _github_headers(token)
    try:
        if http_client is not None:
            resp = http_client.get(f"{_GITHUB_API}/user", headers=headers, timeout=10.0)
        else:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(f"{_GITHUB_API}/user", headers=headers)
    except Exception as exc:  # noqa: BLE001
        return GitHubTokenInfoResponse(
            configured=True,
            valid=False,
            token_kind=kind,
            error=f"GitHub API unreachable ({type(exc).__name__}).",
        )

    scopes = _parse_scopes(resp.headers)
    rem = _parse_int_header(resp.headers, "x-ratelimit-remaining")
    lim = _parse_int_header(resp.headers, "x-ratelimit-limit")

    if resp.status_code != 200:
        return GitHubTokenInfoResponse(
            configured=True,
            valid=False,
            token_kind=kind,
            scopes=scopes,
            rate_limit_remaining=rem,
            rate_limit_limit=lim,
            error=f"GitHub returned HTTP {resp.status_code} while validating GITHUB_TOKEN.",
        )

    body = resp.json() if resp.content else {}
    return GitHubTokenInfoResponse(
        configured=True,
        valid=True,
        login=body.get("login"),
        token_kind=kind,
        scopes=scopes,
        rate_limit_remaining=rem,
        rate_limit_limit=lim,
    )


def fetch_account_repos(
    token: str | None,
    opted_in: list[str],
    paused: list[str],
    locks: dict[str, RepoLockInfo],
    http_client: httpx.Client | None = None,
    max_pages: int = 3,
) -> GitHubReposResponse:
    """Fetch authenticated user's GitHub repositories (up to 300) merged with allowlist/pause/lock state."""
    token_info = fetch_token_info(token, http_client=http_client)
    if not token_info.valid or not token:
        return GitHubReposResponse(
            connected=False,
            login=token_info.login,
            scopes=token_info.scopes,
            token_kind=token_info.token_kind,
            rate_limit_remaining=token_info.rate_limit_remaining,
            rate_limit_limit=token_info.rate_limit_limit,
            error=token_info.error,
            repos=[],
        )

    opted_set = {r.strip().lower() for r in opted_in}
    paused_set = {r.strip().lower() for r in paused}
    headers = _github_headers(token)
    raw_items: list[dict[str, Any]] = []
    next_url: str | None = (
        f"{_GITHUB_API}/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member"
    )

    try:
        pages = 0
        while next_url and pages < max_pages:
            if http_client is not None:
                resp = http_client.get(next_url, headers=headers, timeout=10.0)
            else:
                with httpx.Client(timeout=10.0) as client:
                    resp = client.get(next_url, headers=headers)
            if resp.status_code != 200:
                return GitHubReposResponse(
                    connected=False,
                    login=token_info.login,
                    scopes=token_info.scopes,
                    token_kind=token_info.token_kind,
                    error=f"GitHub /user/repos failed with HTTP {resp.status_code}.",
                    repos=[],
                )
            page_data = resp.json()
            if isinstance(page_data, list):
                raw_items.extend(item for item in page_data if isinstance(item, dict))
            next_url = _next_link(resp.headers)
            pages += 1
    except Exception as exc:  # noqa: BLE001
        return GitHubReposResponse(
            connected=False,
            login=token_info.login,
            scopes=token_info.scopes,
            token_kind=token_info.token_kind,
            error=f"Failed listing GitHub repositories ({type(exc).__name__}).",
            repos=[],
        )

    repos: list[GitHubAccountRepo] = []
    for item in raw_items:
        full_name = str(item.get("full_name", "")).strip()
        if not full_name:
            continue
        norm = full_name.lower()
        owner_obj = item.get("owner") or {}
        perms_obj = item.get("permissions") or {}
        lock_info = locks.get(norm)
        repos.append(
            GitHubAccountRepo(
                full_name=full_name,
                name=str(item.get("name", "")),
                owner=str(owner_obj.get("login", "")),
                private=bool(item.get("private", False)),
                fork=bool(item.get("fork", False)),
                archived=bool(item.get("archived", False)),
                default_branch=str(item.get("default_branch", "main")),
                language=item.get("language"),
                open_issues_count=int(item.get("open_issues_count", 0)),
                pushed_at=item.get("pushed_at"),
                html_url=str(item.get("html_url", "")),
                permissions=GitHubRepoPermissions(
                    admin=bool(perms_obj.get("admin", False)),
                    maintain=bool(perms_obj.get("maintain", False)),
                    push=bool(perms_obj.get("push", False)),
                    pull=bool(perms_obj.get("pull", True)),
                ),
                opted_in=norm in opted_set,
                paused=norm in paused_set,
                locked=bool(lock_info and lock_info.locked),
            )
        )

    repos.sort(key=lambda r: (not r.opted_in, r.archived, -(len(r.pushed_at or "") > 0), r.full_name.lower()))
    # Keep opted-in first, then most recently pushed
    repos.sort(key=lambda r: (0 if r.opted_in else 1, r.archived, r.full_name.lower()))

    return GitHubReposResponse(
        connected=True,
        login=token_info.login,
        scopes=token_info.scopes,
        token_kind=token_info.token_kind,
        rate_limit_remaining=token_info.rate_limit_remaining,
        rate_limit_limit=token_info.rate_limit_limit,
        repos=repos,
    )


def sync_github_actions_variables(
    token: str | None,
    target_repo: str | None,
    settings: Settings,
    scheduled_dry_run: bool,
    http_client: httpx.Client | None = None,
) -> GitHubSyncResponse:
    """Sync non-secret operational settings into GitHub Actions repository variables."""
    if not token or not token.strip():
        return GitHubSyncResponse(ok=False, target_repo=target_repo, error="GITHUB_TOKEN is not configured.")
    if not target_repo:
        return GitHubSyncResponse(ok=False, error="Could not detect GitHub origin repository.")

    variables: dict[str, str] = {
        "OPTED_IN_REPOS": ",".join(settings.repo_list),
        "PAUSED_REPOS": ",".join(settings.paused_repos),
        "AUTONOMY_TIER": settings.autonomy_tier,
        "AUTO_MERGE_TIER_2": "true" if settings.auto_merge_tier_2 else "false",
        "GEMINI_MODEL": settings.gemini_model,
        "MAX_PRS_PER_DAY": str(settings.max_prs_per_run),
        "MAX_TOKENS_PER_DAY": str(settings.max_tokens_per_run),
        "MAX_PRS_PER_REPO_PER_DAY": str(settings.max_prs_per_repo_per_day),
        "MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY": str(
            settings.max_tasks_implemented_per_repo_per_day
        ),
        "MAX_TASKS_EVALUATED_PER_REPO": str(settings.max_tasks_evaluated_per_repo),
        "MAX_REPOS_PER_DAY": str(settings.max_repos_per_day),
        "ALLOW_REPO_CREATION": "true" if settings.allow_repo_creation else "false",
        "ENABLE_OSV_CHECK": "true" if settings.enable_osv_check else "false",
        "SCHEDULED_DRY_RUN": "true" if scheduled_dry_run else "false",
    }
    if settings.ideas_repo:
        variables["IDEAS_REPO"] = settings.ideas_repo

    headers = _github_headers(token)
    results: list[GitHubSyncResultItem] = []

    def _sync_one(client: httpx.Client, name: str, value: str) -> GitHubSyncResultItem:
        patch_url = f"{_GITHUB_API}/repos/{target_repo}/actions/variables/{name}"
        post_url = f"{_GITHUB_API}/repos/{target_repo}/actions/variables"
        try:
            r = client.patch(patch_url, headers=headers, json={"name": name, "value": value})
            if r.status_code == 404:
                r = client.post(post_url, headers=headers, json={"name": name, "value": value})
            if r.status_code in {201, 204}:
                return GitHubSyncResultItem(name=name, ok=True, detail="Synced")
            return GitHubSyncResultItem(
                name=name,
                ok=False,
                detail=f"HTTP {r.status_code}: ensure token has Actions Variables write permission",
            )
        except Exception as exc:  # noqa: BLE001
            return GitHubSyncResultItem(name=name, ok=False, detail=redact_secrets(str(exc)))

    if http_client is not None:
        for k, v in variables.items():
            results.append(_sync_one(http_client, k, v))
    else:
        with httpx.Client(timeout=10.0) as client:
            for k, v in variables.items():
                results.append(_sync_one(client, k, v))

    all_ok = all(item.ok for item in results)
    return GitHubSyncResponse(
        ok=all_ok,
        target_repo=target_repo,
        results=results,
        error=None if all_ok else "One or more GitHub Actions variables failed to sync (check token permissions).",
    )


def trigger_github_workflow(
    token: str | None,
    target_repo: str | None,
    *,
    ref: str,
    repo_input: str | None,
    task: str,
    dry_run: bool,
    inspect_only: bool,
    scaffold_ideas: bool,
    propose_extractions: bool,
    http_client: httpx.Client | None = None,
) -> tuple[bool, str]:
    """Dispatch `.github/workflows/agent_cron.yml` on GitHub Actions."""
    if not token or not token.strip():
        return False, "GITHUB_TOKEN is not configured."
    if not target_repo:
        return False, "Could not detect GitHub origin repository."

    url = f"{_GITHUB_API}/repos/{target_repo}/actions/workflows/agent_cron.yml/dispatches"
    payload = {
        "ref": ref,
        "inputs": {
            "repo": repo_input or "",
            "task": task,
            "dry_run": "true" if dry_run else "false",
            "inspect_only": "true" if inspect_only else "false",
            "scaffold_ideas": "true" if scaffold_ideas else "false",
            "propose_extractions": "true" if propose_extractions else "false",
        },
    }
    headers = _github_headers(token)
    try:
        if http_client is not None:
            resp = http_client.post(url, headers=headers, json=payload, timeout=10.0)
        else:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=headers, json=payload)
        if resp.status_code == 204:
            return True, f"Triggered agent_cron.yml on {target_repo}@{ref}."
        return (
            False,
            f"GitHub workflow dispatch returned HTTP {resp.status_code}. Ensure agent_cron.yml exists on '{ref}' and token has workflow/actions:write scope.",
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"Workflow dispatch failed ({type(exc).__name__})."
