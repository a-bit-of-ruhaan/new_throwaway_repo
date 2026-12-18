"""Local persistence helpers for runs, readiness checklist, SQLite locks, git snapshot, and safe config updates."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from src.api.config_meta import DANGER_CONFIRMATION_KEYS, SPECS_BY_KEY
from src.api.schemas import (
    GitSnapshot,
    ReadinessItem,
    RepoLockInfo,
    RunRecord,
)
from src.config import Settings, get_settings
from src.guards.state_store import ProductionStateStore
from src.logging_config import get_logger, redact_secrets

_LOGGER = get_logger("api.state_store")

_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

DEFAULT_P0_ITEMS: tuple[dict[str, Any], ...] = (
    {
        "id": "p0-1",
        "title": "Resolve protected-branch bootstrap exception",
        "detail": "New-repo scaffolder uses auto_init=True and pushes ONLY to ai/scaffold-* branch with a Draft PR (never main).",
        "done": True,
    },
    {
        "id": "p0-2",
        "title": "Persist workflow state for STATE_DB_PATH",
        "detail": "Supports PostgreSQL via DATABASE_URL in cloud and SQLite WAL locally via ProductionStateStore.",
        "done": True,
    },
    {
        "id": "p0-3",
        "title": "Represent OSV lookup failures explicitly as UNKNOWN",
        "detail": "Prevent caught OSV request errors from resembling '0 advisories detected'.",
        "done": False,
    },
    {
        "id": "p0-4",
        "title": "Enforce declared runtime, per-repo & CI limits",
        "detail": "MAX_GLOBAL_RUNTIME_SECONDS, MAX_REPO_RUNTIME_SECONDS, and per-repo daily PR/task quotas enforced in orchestrator.",
        "done": True,
    },
    {
        "id": "p0-5",
        "title": "Implement durable --resume checkpoints or remove flag",
        "detail": "Durable batch_runs and repo_checkpoints skip already-completed UTC-day repositories on --resume.",
        "done": True,
    },
    {
        "id": "p0-6",
        "title": "Harden SQLite lock acquisition into atomic transaction",
        "detail": "Atomic INSERT...ON CONFLICT DO UPDATE WHERE expires_at <= acquired_at with 60s lease heartbeats.",
        "done": True,
    },
    {
        "id": "p0-7",
        "title": "Exercise live staging path end-to-end",
        "detail": "Verify Actions auth, cross-repo token scope, branch push, PR creation, and CI checks.",
        "done": False,
    },
    {
        "id": "p0-8",
        "title": "Validate 4 Docker-marked tests on a live Docker host",
        "detail": "Confirm network=none isolation and container limits on an active Docker daemon.",
        "done": False,
    },
    {
        "id": "p0-9",
        "title": "Audit minimal workflow token permissions",
        "detail": "Verify least-privilege permissions across every allowlisted repository boundary.",
        "done": True,
    },
)


def validate_repo_slug(repo: str) -> str:
    """Validate strict `owner/repo` format without path traversal."""
    cleaned = repo.strip()
    if not _REPO_NAME_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Invalid repository format '{repo}'; expected 'owner/repo'.")
    return cleaned


def format_ttl(seconds: int) -> str:
    """Format remaining seconds as HH:MM:SS."""
    clamped = max(0, seconds)
    hrs, rem = divmod(clamped, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


class ControlPlaneStore:
    """Manages local JSON/SQLite state and safe non-secret config persistence."""

    def __init__(
        self,
        root_dir: Path | None = None,
        data_dir: Path | None = None,
        env_path: Path | None = None,
    ) -> None:
        self.root_dir: Path = (root_dir or Path.cwd()).resolve()
        self.data_dir: Path = (data_dir or (self.root_dir / "data")).resolve()
        self.env_path: Path = (env_path or (self.root_dir / ".env")).resolve()
        self.runs_dir: Path = self.data_dir / "runs"
        self.reports_dir: Path = self.data_dir / "reports"
        self.readiness_path: Path = self.data_dir / "readiness.json"
        self.overrides_path: Path = self.data_dir / "config_overrides.json"

    def env_file_present(self) -> bool:
        """Return True if a `.env` file exists on disk."""
        return self.env_path.is_file()

    def _load_overrides(self) -> dict[str, Any]:
        if not self.overrides_path.is_file():
            return {}
        try:
            raw = json.loads(self.overrides_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_overrides(self, overrides: dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.overrides_path.write_text(json.dumps(overrides, indent=2), encoding="utf-8")

    def get_settings(self) -> Settings:
        """Load validated Pydantic Settings from `.env`/env plus any non-secret overrides.

        Values explicitly present in `self.env_path` take precedence over inherited shell
        environment variables so UI updates to `.env` (e.g. OPTED_IN_REPOS) always take effect.
        """
        env_arg = self.env_path if self.env_path.is_file() else None
        init_kwargs: dict[str, Any] = {}
        if env_arg is not None:
            raw_env = dotenv_values(env_arg)
            alias_map: dict[str, str] = {
                "OPTED_IN_REPOS": "github_opted_in_repos",
                "GITHUB_OPTED_IN_REPOS": "github_opted_in_repos",
                "PAUSED_REPOS": "paused_repos",
                "MAX_PRS_PER_DAY": "max_prs_per_run",
                "MAX_PRS_PER_RUN": "max_prs_per_run",
                "MAX_TOKENS_PER_DAY": "max_tokens_per_run",
                "MAX_TOKENS_PER_RUN": "max_tokens_per_run",
            }
            for env_key, raw_val in raw_env.items():
                if raw_val is None:
                    continue
                attr = alias_map.get(env_key)
                if attr is None and env_key in SPECS_BY_KEY:
                    attr = SPECS_BY_KEY[env_key].attr
                if attr is None:
                    continue
                spec = SPECS_BY_KEY.get(env_key)
                if spec is not None and spec.is_secret and raw_val.strip() == "":
                    init_kwargs[attr] = None
                else:
                    init_kwargs[attr] = raw_val

        base = Settings(_env_file=env_arg, **init_kwargs)
        overrides = self._load_overrides()
        if not overrides:
            return base
        attr_updates: dict[str, Any] = {}
        for key, val in overrides.items():
            if key == "OPTED_IN_REPOS":
                attr_updates["github_opted_in_repos"] = val
            elif key == "PAUSED_REPOS":
                attr_updates["paused_repos"] = val
            elif key in SPECS_BY_KEY and not SPECS_BY_KEY[key].is_secret:
                attr_updates[SPECS_BY_KEY[key].attr] = val
        if not attr_updates:
            return base
        merged = base.model_dump()
        merged.update(attr_updates)
        return Settings.model_validate(merged)

    def _write_env_updates(self, env_updates: dict[str, str]) -> None:
        """Update specific non-secret keys in `.env` while preserving comments and secrets."""
        existing_lines = (
            self.env_path.read_text(encoding="utf-8").splitlines()
            if self.env_path.is_file()
            else []
        )
        seen: set[str] = set()
        new_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in env_updates:
                    new_lines.append(f"{key}={env_updates[key]}")
                    seen.add(key)
                    continue
            new_lines.append(line)
        for key, val in env_updates.items():
            if key not in seen:
                new_lines.append(f"{key}={val}")
        self.env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    @staticmethod
    def _serialize_env_value(val: Any) -> str:
        if isinstance(val, bool):
            return "true" if val else "false"
        if isinstance(val, list):
            return ",".join(str(v) for v in val)
        if val is None:
            return ""
        return str(val)

    def update_config(
        self,
        updates: dict[str, Any],
        confirmation_phrase: str | None = None,
    ) -> Settings:
        """Validate and persist non-secret config updates, guarding Danger Zone toggles."""
        if not updates:
            return self.get_settings()

        current = self.get_settings()
        attr_patch: dict[str, Any] = {}
        env_patch: dict[str, str] = {}
        override_patch: dict[str, Any] = {}

        for key, raw_val in updates.items():
            if key in {"OPTED_IN_REPOS", "PAUSED_REPOS"}:
                items = [validate_repo_slug(x) for x in raw_val] if isinstance(raw_val, list) else []
                attr_name = "github_opted_in_repos" if key == "OPTED_IN_REPOS" else "paused_repos"
                attr_patch[attr_name] = items
                env_patch[key] = ",".join(items)
                override_patch[key] = items
                continue

            spec = SPECS_BY_KEY.get(key)
            if spec is None:
                raise ValueError(f"Unknown or unsupported config setting: '{key}'.")

            if spec.is_secret:
                secret_str = str(raw_val or "").strip()
                if secret_str == "[REDACTED]":
                    raise ValueError(f"Cannot set secret '{key}' to placeholder '[REDACTED]'.")
                if not self.env_path.is_file():
                    raise ValueError(
                        f"Cannot persist secret '{key}' without a `.env` file. Create `.env` from `.env.example` first."
                    )
                coerced_secret = None if not secret_str else secret_str
                attr_patch[spec.attr] = coerced_secret
                env_patch[key] = secret_str
                continue

            if not spec.editable:
                raise ValueError(f"Setting '{key}' cannot be modified via API.")

            if key in DANGER_CONFIRMATION_KEYS:
                current_val = bool(getattr(current, spec.attr))
                target_val = bool(raw_val)
                if not current_val and target_val:
                    if confirmation_phrase != key:
                        raise PermissionError(
                            f"Enabling '{key}' requires exact typed confirmation_phrase='{key}'."
                        )

            coerced = None if (raw_val == "" and key in {"IDEAS_REPO", "STATE_DB_PATH"}) else raw_val
            attr_patch[spec.attr] = coerced
            env_patch[key] = self._serialize_env_value(coerced)
            override_patch[key] = coerced

        candidate_data = current.model_dump()
        candidate_data.update(attr_patch)
        validated = Settings.model_validate(candidate_data)

        if self.env_path.is_file():
            self._write_env_updates(env_patch)
            overrides = self._load_overrides()
            for key in override_patch:
                overrides.pop(key, None)
            if overrides or self.overrides_path.is_file():
                self._save_overrides(overrides)
        else:
            overrides = self._load_overrides()
            overrides.update(override_patch)
            self._save_overrides(overrides)

        get_settings.cache_clear()
        return validated

    def state_db_path(self, settings: Settings | None = None) -> Path:
        """Resolve SQLite database path cleanly."""
        cfg = settings or self.get_settings()
        if cfg.state_db_path is not None:
            p = Path(cfg.state_db_path)
            return p if p.is_absolute() else (self.root_dir / p)
        return self.data_dir / "agent_state.db"

    def get_production_store(self, settings: Settings | None = None) -> ProductionStateStore:
        """Return a transactional ProductionStateStore backed by PostgreSQL or SQLite WAL."""
        cfg = settings or self.get_settings()
        db_url = cfg.database_url.get_secret_value() if cfg.database_url else None
        return ProductionStateStore(db_path=self.state_db_path(cfg), database_url=db_url)

    def list_locks(self, settings: Settings | None = None) -> dict[str, RepoLockInfo]:
        """Inspect active repository_locks across SQLite WAL or PostgreSQL."""
        cfg = settings or self.get_settings()
        if not cfg.database_url and not self.state_db_path(cfg).is_file():
            return {}
        prod_store = self.get_production_store(cfg)
        now = time.time()
        locks: dict[str, RepoLockInfo] = {}
        for row in prod_store.list_active_locks():
            exp = float(row["expires_at"])
            rem = max(0, int(exp - now))
            locks[str(row["repo_full_name"]).lower()] = RepoLockInfo(
                locked=True,
                owner_token=str(row["owner_token"]),
                acquired_at=float(row["acquired_at"]),
                expires_at=exp,
                remaining_seconds=rem,
                ttl_display=format_ttl(rem),
            )
        return locks

    def acquire_lock(self, repo_full_name: str, settings: Settings | None = None) -> RepoLockInfo:
        """Atomically acquire a repository lock using configured LOCK_TTL_SECONDS."""
        cfg = settings or self.get_settings()
        prod_store = self.get_production_store(cfg)
        ttl = cfg.lock_ttl_seconds
        token = f"ui-{os.getpid()}-{time.time_ns()}"
        acquired = prod_store.acquire_lock(repo_full_name, owner_token=token, ttl_seconds=ttl)
        if not acquired:
            raise TimeoutError(f"Repository '{repo_full_name}' is already locked.")
        now = time.time()
        return RepoLockInfo(
            locked=True,
            owner_token=acquired,
            acquired_at=now,
            expires_at=now + ttl,
            remaining_seconds=ttl,
            ttl_display=format_ttl(ttl),
        )

    def release_lock(self, repo_full_name: str, settings: Settings | None = None) -> bool:
        """Release any repository lock held for `repo_full_name`."""
        cfg = settings or self.get_settings()
        if not cfg.database_url and not self.state_db_path(cfg).is_file():
            return False
        return self.get_production_store(cfg).release_lock(repo_full_name)

    def get_readiness(self) -> list[ReadinessItem]:
        """Load the 9-item P0 readiness checklist from `data/readiness.json`."""
        if not self.readiness_path.is_file():
            return [ReadinessItem.model_validate(item) for item in DEFAULT_P0_ITEMS]
        try:
            raw = json.loads(self.readiness_path.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                return [ReadinessItem.model_validate(item) for item in raw]
        except Exception:  # noqa: BLE001
            pass
        return [ReadinessItem.model_validate(item) for item in DEFAULT_P0_ITEMS]

    def set_readiness_item(self, item_id: str, done: bool) -> list[ReadinessItem]:
        """Toggle a P0 readiness checklist item and persist to `data/readiness.json`."""
        items = self.get_readiness()
        found = False
        updated: list[ReadinessItem] = []
        for item in items:
            if item.id == item_id:
                found = True
                updated.append(item.model_copy(update={"done": done}))
            else:
                updated.append(item)
        if not found:
            raise KeyError(f"Readiness item '{item_id}' not found.")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.readiness_path.write_text(
            json.dumps([item.model_dump() for item in updated], indent=2),
            encoding="utf-8",
        )
        return updated

    def save_run(self, run: RunRecord) -> None:
        """Persist a RunRecord JSON under `data/runs/`."""
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        target = self.runs_dir / f"{run.id}.json"
        safe_json = redact_secrets(run.model_dump_json(indent=2))
        target.write_text(safe_json, encoding="utf-8")

    def list_runs(self, limit: int = 50) -> list[RunRecord]:
        """Load persisted runs newest-first from `data/runs/`."""
        if not self.runs_dir.is_dir():
            return []
        files = sorted(
            self.runs_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        runs: list[RunRecord] = []
        for path in files[:limit]:
            try:
                runs.append(RunRecord.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("failed_loading_run_record", extra={"file": path.name, "error": str(exc)})
        runs.sort(key=lambda r: r.timestamp, reverse=True)
        return runs

    def get_run(self, run_id: str) -> RunRecord | None:
        """Load one persisted RunRecord by ID."""
        if not re.match(r"^[A-Za-z0-9_-]+$", run_id):
            return None
        path = self.runs_dir / f"{run_id}.json"
        if not path.is_file():
            return None
        try:
            return RunRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def save_report(self, run_id: str, json_content: str, md_content: str) -> None:
        """Persist redacted JSON and Markdown reports under `data/reports/`."""
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        (self.reports_dir / f"{run_id}.json").write_text(
            redact_secrets(json_content), encoding="utf-8"
        )
        (self.reports_dir / f"{run_id}.md").write_text(
            redact_secrets(md_content), encoding="utf-8"
        )

    def read_report(self, run_id: str, fmt: str) -> str | None:
        """Read a persisted report artifact if available."""
        if not re.match(r"^[A-Za-z0-9_-]+$", run_id):
            return None
        ext = "json" if fmt == "json" else "md"
        path = self.reports_dir / f"{run_id}.{ext}"
        if path.is_file():
            return redact_secrets(path.read_text(encoding="utf-8"))
        return None

    def read_git_snapshot(self) -> GitSnapshot:
        """Read current local git branch, HEAD SHA, and ahead/behind safely via subprocess list args."""
        if not (self.root_dir / ".git").exists():
            return GitSnapshot(available=False, error="No .git directory in workspace.")

        def _git(args: list[str]) -> str | None:
            try:
                proc = subprocess.run(
                    ["git", *args],
                    cwd=self.root_dir,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    shell=False,
                    check=False,
                )
                if proc.returncode == 0:
                    return proc.stdout.strip()
            except Exception:  # noqa: BLE001
                return None
            return None

        branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])
        head_sha = _git(["rev-parse", "--short", "HEAD"])
        if not branch and not head_sha:
            return GitSnapshot(available=False, error="Unable to query local git status.")

        upstream = _git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
        ahead = 0
        behind = 0
        if upstream:
            counts = _git(["rev-list", "--left-right", "--count", f"{upstream}...HEAD"])
            if counts:
                parts = counts.split()
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    behind = int(parts[0])
                    ahead = int(parts[1])

        return GitSnapshot(
            available=True,
            branch=branch,
            head_sha=head_sha,
            upstream=upstream,
            ahead=ahead,
            behind=behind,
        )
