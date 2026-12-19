"""Pre-flight GitHub API token permission and repository health audit (P0-9)."""

from __future__ import annotations

from typing import Any

import httpx

from src.agent.resilience import retry_with_backoff

_TRANSIENT_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


class _TransientGitHubError(RuntimeError):
    def __init__(self, status_code: int, headers: Any) -> None:
        super().__init__(f"GitHub API HTTP {status_code}")
        self.status_code = status_code
        self.headers = headers


def check_repo_permissions(
    repo_full_name: str,
    github_token: str | None,
    *,
    dry_run: bool = False,
    http_client: httpx.Client | None = None,
    timeout: float = 15.0,
) -> tuple[bool, str]:
    """Verify GitHub token read/push permissions and non-archived status before LLM/Docker work."""
    if not github_token:
        return False, "GITHUB_TOKEN is not configured"

    url = f"https://api.github.com/repos/{repo_full_name}"
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "autonomous-repo-maintainer/1.0",
    }

    def _fetch() -> dict[str, Any]:
        if http_client is not None:
            resp = http_client.get(url, headers=headers, timeout=timeout)
        else:
            with httpx.Client(timeout=timeout) as client:
                resp = client.get(url, headers=headers)
        if resp.status_code in _TRANSIENT_STATUSES:
            raise _TransientGitHubError(resp.status_code, resp.headers)
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise ValueError("GitHub API returned unexpected non-object repository payload")
        return payload

    try:
        meta = retry_with_backoff(
            _fetch,
            max_attempts=3,
            retryable_exceptions=(
                _TransientGitHubError,
                httpx.TimeoutException,
                httpx.TransportError,
                TimeoutError,
                ConnectionError,
                OSError,
            ),
            operation_name=f"gh_preflight:{repo_full_name}",
        )
    except httpx.HTTPStatusError as exc:
        return False, f"GitHub API HTTP {exc.response.status_code} checking repository permissions"
    except _TransientGitHubError as exc:
        return False, f"GitHub API HTTP {exc.status_code} checking repository permissions"
    except Exception as exc:  # noqa: BLE001
        return False, f"Pre-flight permission check failed: {exc}"

    if meta.get("archived"):
        return False, "Repository is archived"
    perms = meta.get("permissions") or {}
    if not isinstance(perms, dict):
        perms = {}
    if not perms.get("pull", True):
        return False, "Token lacks pull/read permission on repository"
    if not dry_run and not perms.get("push", False):
        return False, "Token lacks push permission required for live PR creation"
    return True, "ok"
