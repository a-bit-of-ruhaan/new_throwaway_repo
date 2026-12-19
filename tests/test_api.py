"""Offline unit and API safety tests for the local control plane (`src/api/`)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.agent.dependencies import (
    DependencySpec,
    check_osv_with_status,
    format_dependency_report,
)
from src.api.app import create_app
from src.api.state_store import ControlPlaneStore
from src.logging_config import clear_recent_logs, get_logger


def _make_test_client(
    tmp_path: Path,
    *,
    env_content: str | None = None,
    docker_ok: bool = True,
) -> TestClient:
    root = tmp_path / "repo_root"
    root.mkdir(parents=True, exist_ok=True)
    data_dir = root / "data"
    env_path = root / ".env"
    if env_content is not None:
        env_path.write_text(env_content, encoding="utf-8")

    store = ControlPlaneStore(root_dir=root, data_dir=data_dir, env_path=env_path)
    docker_probe = (
        (lambda: (True, None))
        if docker_ok
        else (lambda: (False, "Docker daemon unreachable"))
    )
    app = create_app(store=store, docker_probe=docker_probe)
    return TestClient(app)


def test_secret_redaction_across_config_export_and_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raw tokens, API keys, and Discord webhooks must never leak from API responses."""
    for var in ("GITHUB_TOKEN", "GEMINI_API_KEY", "DISCORD_WEBHOOK_URL", "OPTED_IN_REPOS", "CONTROL_PLANE_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    gh_secret = "ghp_superSecretTokenValue1234567890abcdef"
    gemini_secret = "AIzaSySuperSecretKeyValue1234567890123"
    discord_secret = "https://discord.com/api/webhooks/123456789012345678/SecretWebhookTokenABC"

    client = _make_test_client(
        tmp_path,
        env_content=(
            f"GITHUB_TOKEN={gh_secret}\n"
            f"GEMINI_API_KEY={gemini_secret}\n"
            f"DISCORD_WEBHOOK_URL={discord_secret}\n"
            "OPTED_IN_REPOS=acme/demo\n"
        ),
    )

    cfg_res = client.get("/api/config")
    assert cfg_res.status_code == 200
    assert cfg_res.headers.get("cache-control") == "no-store"
    body_text = cfg_res.text
    assert gh_secret not in body_text
    assert gemini_secret not in body_text
    assert discord_secret not in body_text
    cfg_json = cfg_res.json()
    assert cfg_json["secrets_presence"]["GITHUB_TOKEN"] is True
    assert cfg_json["secrets_presence"]["GEMINI_API_KEY"] is True
    assert cfg_json["secrets_presence"]["DISCORD_WEBHOOK_URL"] is True

    export_res = client.get("/api/config/env-export")
    assert export_res.status_code == 200
    export_content = export_res.json()["content"]
    assert gh_secret not in export_content
    assert gemini_secret not in export_content
    assert discord_secret not in export_content
    assert "GITHUB_TOKEN=[REDACTED]" in export_content
    assert "GEMINI_API_KEY=[REDACTED]" in export_content
    assert "DISCORD_WEBHOOK_URL=[REDACTED]" in export_content

    clear_recent_logs()
    logger = get_logger("api.test_redaction")
    logger.info("leaked token=%s key=%s hook=%s", gh_secret, gemini_secret, discord_secret)
    logs_res = client.get("/api/logs/recent")
    assert logs_res.status_code == 200
    assert gh_secret not in logs_res.text
    assert gemini_secret not in logs_res.text
    assert discord_secret not in logs_res.text
    assert "[REDACTED_GITHUB_TOKEN]" in logs_res.text


def test_allowlist_rejection_on_runs_pause_and_locks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-opted-in repositories must be rejected with 403 across runs, pause, and locks."""
    for var in ("OPTED_IN_REPOS", "PAUSED_REPOS", "CONTROL_PLANE_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    client = _make_test_client(
        tmp_path,
        env_content="OPTED_IN_REPOS=acme/allowed-repo\n",
    )

    run_res = client.post(
        "/api/runs",
        json={"scope": "repo", "repo": "evil/unlisted-repo", "task": "auto", "dry_run": True},
    )
    assert run_res.status_code == 403

    pause_res = client.post("/api/repos/evil/unlisted-repo/pause")
    assert pause_res.status_code == 403

    lock_res = client.post("/api/repos/evil/unlisted-repo/lock/acquire")
    assert lock_res.status_code == 403

    unlock_res = client.post("/api/repos/evil/unlisted-repo/lock/release")
    assert unlock_res.status_code == 403


def test_docker_offline_fails_closed_for_live_runs_but_allows_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offline Docker blocks sandboxed runs while still serving health, status, locks, and config."""
    for var in ("OPTED_IN_REPOS", "GITHUB_TOKEN", "GEMINI_API_KEY", "CONTROL_PLANE_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    # Ensure RunManager honors injected docker_probe even on CI hosts where Docker is online
    monkeypatch.setattr("src.api.run_manager.DockerSandboxRunner.health_check", lambda _self: True)

    client = _make_test_client(
        tmp_path,
        env_content=(
            "OPTED_IN_REPOS=acme/demo\n"
            "GITHUB_TOKEN=ghp_1234567890abcdefghij1234567890\n"
            "GEMINI_API_KEY=AIzaSy1234567890abcdefghij123456789\n"
        ),
        docker_ok=False,
    )

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["docker_healthy"] is False

    assert client.get("/api/status").status_code == 200
    assert client.get("/api/repos").status_code == 200
    assert client.get("/api/config").status_code == 200

    # Non-inspect run must fail closed when Docker is offline
    blocked = client.post(
        "/api/runs",
        json={"scope": "repo", "repo": "acme/demo", "task": "auto", "dry_run": True, "inspect_only": False},
    )
    assert blocked.status_code == 400
    assert "Docker" in blocked.json()["detail"]


def test_danger_zone_requires_typed_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enabling AUTO_MERGE_TIER_2 or ALLOW_REPO_CREATION requires exact typed confirmation."""
    for var in ("AUTO_MERGE_TIER_2", "ALLOW_REPO_CREATION", "CONTROL_PLANE_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    client = _make_test_client(tmp_path, env_content="OPTED_IN_REPOS=acme/demo\n")

    for key in ("AUTO_MERGE_TIER_2", "ALLOW_REPO_CREATION"):
        denied = client.patch("/api/config", json={"updates": {key: True}})
        assert denied.status_code == 403

        wrong = client.patch(
            "/api/config",
            json={"updates": {key: True}, "confirmation_phrase": "yes"},
        )
        assert wrong.status_code == 403

        allowed = client.patch(
            "/api/config",
            json={"updates": {key: True}, "confirmation_phrase": key},
        )
        assert allowed.status_code == 200
        field = next(f for f in allowed.json()["fields"] if f["key"] == key)
        assert field["value"] is True

        # Disabling back to False works without confirmation
        disabled = client.patch("/api/config", json={"updates": {key: False}})
        assert disabled.status_code == 200
        field_off = next(f for f in disabled.json()["fields"] if f["key"] == key)
        assert field_off["value"] is False


def test_declared_only_flags_and_unimplemented_cli_honesty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All settings and CLI flags are wired and surfaced accurately."""
    monkeypatch.delenv("CONTROL_PLANE_TOKEN", raising=False)
    client = _make_test_client(tmp_path, env_content="OPTED_IN_REPOS=acme/demo\n")

    cfg = client.get("/api/config").json()
    wiring_map = {f["key"]: f["wiring_status"] for f in cfg["fields"]}

    for key in (
        "MAX_PRS_PER_DAY",
        "MAX_TOKENS_PER_DAY",
        "MAX_GLOBAL_RUNTIME_SECONDS",
        "MAX_REPO_RUNTIME_SECONDS",
        "MAX_PRS_PER_REPO_PER_DAY",
        "MAX_TASKS_IMPLEMENTED_PER_REPO_PER_DAY",
        "MAX_TASKS_EVALUATED_PER_REPO",
        "MAX_CONCURRENT_REPOSITORIES",
        "MAX_CI_MONITOR_SECONDS",
        "LOCK_TTL_SECONDS",
        "SCHEDULER_ENABLED",
        "DATABASE_URL",
    ):
        assert wiring_map[key] == "WIRED"

    audit = client.get("/api/audit").json()
    assert audit["unimplemented_cli_flags"] == []


def test_osv_check_with_status_surfaces_failures_explicitly() -> None:
    """Failed OSV lookups must surface check_failed/unknown rather than clean."""
    deps = [
        DependencySpec("requests", "2.31.0", "PyPI", "requirements.txt", "requests==2.31.0"),
    ]

    def _fail_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    client = httpx.Client(transport=httpx.MockTransport(_fail_handler))
    res = check_osv_with_status(deps, http_client=client)
    assert res.status == "check_failed"
    assert res.findings == []
    assert "UNKNOWN" in res.detail

    report = format_dependency_report(deps, res.findings, osv_status=res.status, osv_detail=res.detail)
    assert "CHECK_FAILED" in report
    assert "none detected" not in report


def test_missing_env_and_empty_repos_graceful_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing .env and empty OPTED_IN_REPOS must degrade cleanly without fake repos."""
    for var in ("OPTED_IN_REPOS", "GITHUB_TOKEN", "GEMINI_API_KEY", "DISCORD_WEBHOOK_URL", "CONTROL_PLANE_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    client = _make_test_client(tmp_path, env_content=None, docker_ok=False)

    health = client.get("/api/health")
    assert health.status_code == 200
    h_json = health.json()
    assert h_json["env_file_present"] is False
    assert h_json["repos_count"] == 0
    assert h_json["status"] == "degraded"

    repos = client.get("/api/repos")
    assert repos.status_code == 200
    assert repos.json()["repos"] == []

    readiness = client.get("/api/readiness")
    assert readiness.status_code == 200
    assert readiness.json()["total_count"] == 9
    patched = client.patch("/api/readiness", json={"id": "p0-1", "done": True})
    assert patched.status_code == 200
    assert any(item["id"] == "p0-1" and item["done"] is True for item in patched.json()["items"])


def test_control_token_and_cors_allowlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional CONTROL_PLANE_TOKEN and strict localhost CORS origins are enforced."""
    monkeypatch.setenv("CONTROL_PLANE_TOKEN", "local-secret-token")
    client = _make_test_client(tmp_path, env_content="OPTED_IN_REPOS=acme/demo\n")

    assert client.get("/api/health").json()["control_token_required"] is True
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-Control-Token": "wrong"}).status_code == 401
    assert client.get("/api/status", headers={"X-Control-Token": "local-secret-token"}).status_code == 200

    allowed_preflight = client.options(
        "/api/health",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed_preflight.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

    blocked_preflight = client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in blocked_preflight.headers


def test_gemini_backup_keys_redaction_and_failover(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4 backup Gemini key slots stay redacted in API responses and failover on quota errors."""
    for var in (
        "GEMINI_API_KEY",
        "GEMINI_API_KEY_BACKUP_1",
        "GEMINI_API_KEY_BACKUP_2",
        "GEMINI_API_KEY_BACKUP_3",
        "GEMINI_API_KEY_BACKUP_4",
        "CONTROL_PLANE_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)

    k0 = "AIzaSyPrimaryKeyValue123456789012345"
    k1 = "AIzaSyBackup1KeyValue123456789012345"
    k2 = "AIzaSyBackup2KeyValue123456789012345"
    k3 = "AIzaSyBackup3KeyValue123456789012345"
    k4 = "AIzaSyBackup4KeyValue123456789012345"

    client = _make_test_client(
        tmp_path,
        env_content=(
            f"GEMINI_API_KEY={k0}\n"
            f"GEMINI_API_KEY_BACKUP_1={k1}\n"
            f"GEMINI_API_KEY_BACKUP_2={k2}\n"
            f"GEMINI_API_KEY_BACKUP_3={k3}\n"
            f"GEMINI_API_KEY_BACKUP_4={k4}\n"
        ),
    )

    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    for key in (k0, k1, k2, k3, k4):
        assert key not in cfg.text
    presence = cfg.json()["secrets_presence"]
    assert presence["GEMINI_API_KEY"] is True
    assert presence["GEMINI_API_KEY_BACKUP_1"] is True
    assert presence["GEMINI_API_KEY_BACKUP_2"] is True
    assert presence["GEMINI_API_KEY_BACKUP_3"] is True
    assert presence["GEMINI_API_KEY_BACKUP_4"] is True

    # Write-only update for backup slot 2 must not echo secret back
    new_b2 = "AIzaSyNewBackup2Key12345678901234567"
    patched = client.patch("/api/config", json={"updates": {"GEMINI_API_KEY_BACKUP_2": new_b2}})
    assert patched.status_code == 200
    assert new_b2 not in patched.text

    # Verify GeminiLLMClient automatic failover when primary raises 429 quota error
    from src.agent.llm import GeminiLLMClient
    from src.agent.schemas import MaintenancePlan
    from src.guards.budget import BudgetGuard

    guard = BudgetGuard(max_prs=3, max_tokens=50_000, max_repos=1)
    llm = GeminiLLMClient(
        api_key=k0,
        model="gemini-4-hydrogen",
        budget_guard=guard,
        backup_api_keys=[k1, k2, k3, k4],
    )
    assert len(llm._clients) == 5

    class _FakeFailingStructured:
        def invoke(self, _messages):
            raise RuntimeError("429 ResourceExhausted: quota exceeded")

    class _FakePassingStructured:
        def invoke(self, _messages):
            plan = MaintenancePlan(
                should_act=False,
                skip_reason="clean",
                task_category="docs_sync",
                task_slug="noop",
                title="Noop",
                rationale="Clean",
                pr_summary="None",
            )
            return {"parsed": plan, "parsing_error": None, "raw": None}

    class _StubLLM:
        def __init__(self, should_fail: bool) -> None:
            self.should_fail = should_fail

        def with_structured_output(self, _schema, include_raw=True):
            return _FakeFailingStructured() if self.should_fail else _FakePassingStructured()

    llm._clients = [
        ("primary", _StubLLM(True)),  # type: ignore[list-item]
        ("backup_1", _StubLLM(False)),  # type: ignore[list-item]
    ]
    parsed, tokens = llm.invoke_structured("sys", "usr", MaintenancePlan)
    assert parsed.should_act is False
    assert tokens > 0
    assert llm._active_idx == 1

    # 504 DEADLINE_EXCEEDED must also trigger failover to the next backup key
    assert llm._is_failover_error(RuntimeError("504 DEADLINE_EXCEEDED: Deadline expired")) is True


def test_github_account_repo_discovery_and_workflow_schedule_update(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub repo picker merges allowlist state and PATCH /api/workflow updates cron & permissions."""
    monkeypatch.delenv("CONTROL_PLANE_TOKEN", raising=False)

    from src.api.github_ops import fetch_account_repos

    def _gh_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            return httpx.Response(
                200,
                json={"login": "ruhaan"},
                headers={"x-oauth-scopes": "repo, workflow", "x-ratelimit-remaining": "4999", "x-ratelimit-limit": "5000"},
            )
        if request.url.path == "/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "full_name": "ruhaan/alpha",
                        "name": "alpha",
                        "owner": {"login": "ruhaan"},
                        "private": True,
                        "fork": False,
                        "archived": False,
                        "default_branch": "main",
                        "language": "Python",
                        "open_issues_count": 2,
                        "pushed_at": "2026-12-17T00:00:00Z",
                        "html_url": "https://github.com/ruhaan/alpha",
                        "permissions": {"admin": True, "maintain": True, "push": True, "pull": True},
                    },
                    {
                        "full_name": "ruhaan/beta",
                        "name": "beta",
                        "owner": {"login": "ruhaan"},
                        "private": False,
                        "fork": False,
                        "archived": False,
                        "default_branch": "main",
                        "language": "TypeScript",
                        "open_issues_count": 0,
                        "pushed_at": "2026-12-16T00:00:00Z",
                        "html_url": "https://github.com/ruhaan/beta",
                        "permissions": {"admin": False, "maintain": False, "push": True, "pull": True},
                    },
                ],
            )
        return httpx.Response(404)

    gh_http = httpx.Client(transport=httpx.MockTransport(_gh_handler))
    res = fetch_account_repos(
        token="ghp_test_token_1234567890abcdef123456",
        opted_in=["ruhaan/alpha"],
        paused=[],
        locks={},
        http_client=gh_http,
    )
    assert res.connected is True
    assert res.login == "ruhaan"
    assert res.scopes == ["repo", "workflow"]
    assert [r.full_name for r in res.repos] == ["ruhaan/alpha", "ruhaan/beta"]
    assert res.repos[0].opted_in is True
    assert res.repos[1].opted_in is False

    # Workflow GET/PATCH against temp repo copy of agent_cron.yml
    root = tmp_path / "wf_repo"
    wf_dir = root / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    src_wf = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "agent_cron.yml"
    (wf_dir / "agent_cron.yml").write_text(src_wf.read_text(encoding="utf-8"), encoding="utf-8")
    (root / ".env").write_text("OPTED_IN_REPOS=ruhaan/alpha\n", encoding="utf-8")

    store = ControlPlaneStore(root_dir=root, data_dir=root / "data", env_path=root / ".env")
    app = create_app(store=store, docker_probe=lambda: (True, None))
    client = TestClient(app)

    wf_get = client.get("/api/workflow")
    assert wf_get.status_code == 200
    assert wf_get.json()["cron"] == "30 6 * * *"

    wf_patch = client.patch(
        "/api/workflow",
        json={
            "utc_hour": 14,
            "utc_minute": 30,
            "permissions": {"contents": "write", "pull_requests": "write", "issues": "read"},
            "timeout_minutes": 45,
            "manual_default_dry_run": False,
            "scheduled_dry_run": True,
        },
    )
    assert wf_patch.status_code == 200
    body = wf_patch.json()
    assert body["cron"] == "30 14 * * *"
    assert body["permissions"]["issues"] == "read"
    assert body["timeout_minutes"] == 45
    assert body["manual_default_dry_run"] is False
    assert body["scheduled_dry_run"] is True


def test_env_file_updates_win_over_stale_process_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OPTED_IN_REPOS written to .env via PATCH /api/config must not be shadowed by stale os.environ."""
    monkeypatch.delenv("CONTROL_PLANE_TOKEN", raising=False)
    monkeypatch.setenv("OPTED_IN_REPOS", "acme/stale-one")

    client = _make_test_client(tmp_path, env_content="OPTED_IN_REPOS=acme/stale-one\n")
    res = client.patch(
        "/api/config",
        json={"updates": {"OPTED_IN_REPOS": ["acme/stale-one", "acme/newly-checked"]}},
    )
    assert res.status_code == 200
    repos = client.get("/api/repos").json()["repos"]
    assert {r["name"] for r in repos} == {"acme/stale-one", "acme/newly-checked"}

