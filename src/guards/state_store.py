"""Crash-safe transactional state store (PostgreSQL in cloud / SQLite WAL locally)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.logging_config import get_logger, redact_secrets

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # Optional when running SQLite-only locally
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]

_LOGGER = get_logger("guards.state_store")

_TERMINAL_CHECKPOINT_STATUSES: tuple[str, ...] = (
    "pr_opened",
    "dry_run_passed",
    "no_action",
    "skipped_paused",
)


def utc_today() -> str:
    """Return current UTC date formatted as YYYY-MM-DD."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class RepoQuotaStatus:
    """Result of evaluating global and per-repository daily quotas."""

    allowed: bool
    reason: str
    global_prs_used: int
    repo_prs_used: int
    repo_tasks_used: int
    tokens_used: int
    repo_tasks_evaluated: int = 0


class ProductionStateStore:
    """Crash-safe, transactional state backend for locks, quotas, batches, and checkpoints."""

    def __init__(self, db_path: Path | str, database_url: str | None = None) -> None:
        self.db_path: Path = Path(db_path)
        self.database_url: str = (database_url or "").strip()
        self.is_postgres: bool = self.database_url.startswith(("postgres://", "postgresql://"))
        self._sqlite_lock = threading.RLock()
        if not self.is_postgres:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        if self.is_postgres:
            if psycopg is None:
                raise RuntimeError("psycopg[binary] is required when DATABASE_URL is set.")
            conn = psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=10)
            try:
                with conn.transaction():
                    yield conn
            finally:
                conn.close()
        else:
            with self._sqlite_lock:
                conn = sqlite3.connect(
                    str(self.db_path),
                    timeout=15.0,
                    isolation_level=None,
                    check_same_thread=False,
                )
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA busy_timeout=10000;")
                conn.execute("PRAGMA foreign_keys=ON;")
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    yield conn
                    conn.execute("COMMIT;")
                except Exception:
                    conn.execute("ROLLBACK;")
                    raise
                finally:
                    conn.close()

    def _p(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def _init_schema(self) -> None:
        statements = (
            """
            CREATE TABLE IF NOT EXISTS daily_usage (
                usage_date TEXT PRIMARY KEY,
                prs_opened INTEGER NOT NULL DEFAULT 0,
                tokens_spent INTEGER NOT NULL DEFAULT 0,
                repos_created INTEGER NOT NULL DEFAULT 0
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS repo_daily_usage (
                usage_date TEXT NOT NULL,
                repo_full_name TEXT NOT NULL,
                tasks_evaluated INTEGER NOT NULL DEFAULT 0,
                tasks_implemented INTEGER NOT NULL DEFAULT 0,
                prs_opened INTEGER NOT NULL DEFAULT 0,
                tokens_spent INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (usage_date, repo_full_name)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS repository_locks (
                repo_full_name TEXT PRIMARY KEY,
                owner_token TEXT NOT NULL,
                acquired_at DOUBLE PRECISION NOT NULL,
                expires_at DOUBLE PRECISION NOT NULL,
                heartbeat_at DOUBLE PRECISION NOT NULL DEFAULT 0
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS batch_runs (
                batch_id TEXT PRIMARY KEY,
                usage_date TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at DOUBLE PRECISION NOT NULL,
                finished_at DOUBLE PRECISION,
                stopped_reason TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS repo_checkpoints (
                usage_date TEXT NOT NULL,
                repo_full_name TEXT NOT NULL,
                batch_id TEXT NOT NULL,
                status TEXT NOT NULL,
                last_step TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                pr_url TEXT,
                error_summary TEXT,
                updated_at DOUBLE PRECISION NOT NULL,
                PRIMARY KEY (usage_date, repo_full_name)
            )
            """,
        )
        with self._tx() as conn:
            for stmt in statements:
                conn.execute(stmt)
            if not self.is_postgres:
                lock_cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(repository_locks)").fetchall()
                }
                if "heartbeat_at" not in lock_cols:
                    conn.execute(
                        "ALTER TABLE repository_locks ADD COLUMN heartbeat_at REAL NOT NULL DEFAULT 0"
                    )
                usage_cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(daily_usage)").fetchall()
                }
                if "repos_created" not in usage_cols:
                    conn.execute(
                        "ALTER TABLE daily_usage ADD COLUMN repos_created INTEGER NOT NULL DEFAULT 0"
                    )

    def ping(self) -> bool:
        """Return True if the configured state database responds to SELECT 1."""
        try:
            with self._tx() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("state_store_ping_failed", extra={"error": type(exc).__name__})
            return False

    # ---------- ATOMIC DISTRIBUTED LOCKS ----------

    def acquire_lock(
        self,
        repo_full_name: str,
        owner_token: str | None = None,
        ttl_seconds: int = 900,
    ) -> str | None:
        """Atomically acquire or take over an expired lock, returning owner_token or None."""
        token = owner_token or f"worker-{uuid.uuid4().hex[:12]}"
        now = time.time()
        expires = now + ttl_seconds
        sql = self._p(
            """
            INSERT INTO repository_locks (repo_full_name, owner_token, acquired_at, expires_at, heartbeat_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(repo_full_name) DO UPDATE SET
                owner_token = excluded.owner_token,
                acquired_at = excluded.acquired_at,
                expires_at = excluded.expires_at,
                heartbeat_at = excluded.heartbeat_at
            WHERE repository_locks.expires_at <= excluded.acquired_at
               OR repository_locks.owner_token = excluded.owner_token
            """
        )
        with self._tx() as conn:
            cur = conn.execute(sql, (repo_full_name, token, now, expires, now))
            return token if cur.rowcount == 1 else None

    def renew_lock(self, repo_full_name: str, owner_token: str, ttl_seconds: int = 900) -> bool:
        """Extend the lease expiration for an actively held repository lock."""
        now = time.time()
        sql = self._p(
            """
            UPDATE repository_locks
            SET expires_at = ?, heartbeat_at = ?
            WHERE repo_full_name = ? AND owner_token = ?
            """
        )
        with self._tx() as conn:
            cur = conn.execute(sql, (now + ttl_seconds, now, repo_full_name, owner_token))
            return cur.rowcount == 1

    def release_lock(self, repo_full_name: str, owner_token: str | None = None) -> bool:
        """Release a repository lock, optionally verified by owner_token."""
        with self._tx() as conn:
            if owner_token:
                cur = conn.execute(
                    self._p(
                        "DELETE FROM repository_locks WHERE repo_full_name = ? AND owner_token = ?"
                    ),
                    (repo_full_name, owner_token),
                )
            else:
                cur = conn.execute(
                    self._p("DELETE FROM repository_locks WHERE LOWER(repo_full_name) = LOWER(?)"),
                    (repo_full_name,),
                )
            return cur.rowcount > 0

    def list_active_locks(self) -> list[dict[str, Any]]:
        """List non-expired repository locks sorted by repository name."""
        now = time.time()
        with self._tx() as conn:
            rows = conn.execute(
                self._p(
                    """
                    SELECT repo_full_name, owner_token, acquired_at, expires_at, heartbeat_at
                    FROM repository_locks
                    WHERE expires_at > ?
                    ORDER BY repo_full_name ASC
                    """
                ),
                (now,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- GLOBAL & PER-REPO QUOTAS ----------

    def check_quotas(
        self,
        repo_full_name: str,
        max_prs_per_day: int,
        max_tokens_per_day: int,
        max_prs_per_repo_per_day: int,
        max_tasks_impl_per_repo_per_day: int,
        usage_date: str | None = None,
        max_tasks_evaluated_per_repo: int | None = None,
    ) -> RepoQuotaStatus:
        """Verify global and per-repository daily quotas before dispatching a repo run."""
        day = usage_date or utc_today()
        with self._tx() as conn:
            g = conn.execute(
                self._p("SELECT prs_opened, tokens_spent FROM daily_usage WHERE usage_date = ?"),
                (day,),
            ).fetchone()
            r = conn.execute(
                self._p(
                    """
                    SELECT prs_opened, tasks_implemented, tasks_evaluated
                    FROM repo_daily_usage
                    WHERE usage_date = ? AND repo_full_name = ?
                    """
                ),
                (day, repo_full_name),
            ).fetchone()

        g_prs = int(g["prs_opened"]) if g else 0
        g_tokens = int(g["tokens_spent"]) if g else 0
        r_prs = int(r["prs_opened"]) if r else 0
        r_tasks = int(r["tasks_implemented"]) if r else 0
        r_eval = int(r["tasks_evaluated"]) if r else 0

        if g_prs >= max_prs_per_day:
            return RepoQuotaStatus(
                False,
                f"Global daily PR limit reached ({g_prs}/{max_prs_per_day})",
                g_prs,
                r_prs,
                r_tasks,
                g_tokens,
                r_eval,
            )
        if g_tokens >= max_tokens_per_day:
            return RepoQuotaStatus(
                False,
                f"Global daily token budget exhausted ({g_tokens}/{max_tokens_per_day})",
                g_prs,
                r_prs,
                r_tasks,
                g_tokens,
                r_eval,
            )
        if r_prs >= max_prs_per_repo_per_day:
            return RepoQuotaStatus(
                False,
                f"Per-repo daily PR limit reached ({r_prs}/{max_prs_per_repo_per_day})",
                g_prs,
                r_prs,
                r_tasks,
                g_tokens,
                r_eval,
            )
        if r_tasks >= max_tasks_impl_per_repo_per_day:
            return RepoQuotaStatus(
                False,
                f"Per-repo daily task limit reached ({r_tasks}/{max_tasks_impl_per_repo_per_day})",
                g_prs,
                r_prs,
                r_tasks,
                g_tokens,
                r_eval,
            )
        if max_tasks_evaluated_per_repo is not None and r_eval >= max_tasks_evaluated_per_repo:
            return RepoQuotaStatus(
                False,
                f"Per-repo daily evaluated task limit reached ({r_eval}/{max_tasks_evaluated_per_repo})",
                g_prs,
                r_prs,
                r_tasks,
                g_tokens,
                r_eval,
            )
        return RepoQuotaStatus(True, "ok", g_prs, r_prs, r_tasks, g_tokens, r_eval)

    def record_usage(
        self,
        repo_full_name: str,
        tokens_delta: int = 0,
        tasks_evaluated_delta: int = 0,
        tasks_implemented_delta: int = 0,
        prs_opened_delta: int = 0,
        usage_date: str | None = None,
        update_global: bool = True,
    ) -> None:
        """Atomically increment per-repository (and optionally global) daily usage counters."""
        day = usage_date or utc_today()
        with self._tx() as conn:
            if update_global:
                conn.execute(
                    self._p(
                        """
                        INSERT INTO daily_usage (usage_date, prs_opened, tokens_spent, repos_created)
                        VALUES (?, ?, ?, 0)
                        ON CONFLICT(usage_date) DO UPDATE SET
                            prs_opened = daily_usage.prs_opened + excluded.prs_opened,
                            tokens_spent = daily_usage.tokens_spent + excluded.tokens_spent
                        """
                    ),
                    (day, prs_opened_delta, tokens_delta),
                )
            conn.execute(
                self._p(
                    """
                    INSERT INTO repo_daily_usage (
                        usage_date, repo_full_name, tasks_evaluated,
                        tasks_implemented, prs_opened, tokens_spent
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(usage_date, repo_full_name) DO UPDATE SET
                        tasks_evaluated = repo_daily_usage.tasks_evaluated + excluded.tasks_evaluated,
                        tasks_implemented = repo_daily_usage.tasks_implemented + excluded.tasks_implemented,
                        prs_opened = repo_daily_usage.prs_opened + excluded.prs_opened,
                        tokens_spent = repo_daily_usage.tokens_spent + excluded.tokens_spent
                    """
                ),
                (
                    day,
                    repo_full_name,
                    tasks_evaluated_delta,
                    tasks_implemented_delta,
                    prs_opened_delta,
                    tokens_delta,
                ),
            )

    def get_daily_status(self, usage_date: str | None = None) -> dict[str, Any]:
        """Return global usage, per-repository usage, and active locks for `usage_date`."""
        day = usage_date or utc_today()
        with self._tx() as conn:
            g = conn.execute(
                self._p("SELECT * FROM daily_usage WHERE usage_date = ?"),
                (day,),
            ).fetchone()
            repos = conn.execute(
                self._p(
                    "SELECT * FROM repo_daily_usage WHERE usage_date = ? ORDER BY repo_full_name ASC"
                ),
                (day,),
            ).fetchall()
        return {
            "usage_date": day,
            "backend": "postgresql" if self.is_postgres else "sqlite-wal",
            "global": (
                dict(g)
                if g
                else {
                    "usage_date": day,
                    "prs_opened": 0,
                    "tokens_spent": 0,
                    "repos_created": 0,
                }
            ),
            "per_repo": [dict(r) for r in repos],
            "active_locks": self.list_active_locks(),
        }

    # ---------- DURABLE CHECKPOINTS & BATCHES ----------

    def start_batch(self, batch_id: str, metadata: dict[str, Any]) -> None:
        """Record the start of a batch run."""
        with self._tx() as conn:
            conn.execute(
                self._p(
                    """
                    INSERT INTO batch_runs (batch_id, usage_date, status, started_at, metadata_json)
                    VALUES (?, ?, 'running', ?, ?)
                    """
                ),
                (batch_id, utc_today(), time.time(), redact_secrets(json.dumps(metadata, default=str))),
            )

    def finish_batch(
        self,
        batch_id: str,
        status_str: str,
        stopped_reason: str | None = None,
    ) -> None:
        """Record completion status and optional stop reason for a batch run."""
        safe_reason = redact_secrets(stopped_reason)[:1000] if stopped_reason else None
        with self._tx() as conn:
            conn.execute(
                self._p(
                    "UPDATE batch_runs SET status = ?, finished_at = ?, stopped_reason = ? WHERE batch_id = ?"
                ),
                (status_str, time.time(), safe_reason, batch_id),
            )

    def get_completed_repos_today(self, usage_date: str | None = None) -> set[str]:
        """Return repositories that already reached a terminal checkpoint on `usage_date`."""
        day = usage_date or utc_today()
        with self._tx() as conn:
            rows = conn.execute(
                self._p(
                    """
                    SELECT repo_full_name FROM repo_checkpoints
                    WHERE usage_date = ? AND status IN (?, ?, ?, ?)
                    """
                ),
                (day, *_TERMINAL_CHECKPOINT_STATUSES),
            ).fetchall()
        return {str(row["repo_full_name"]) for row in rows}

    def save_checkpoint(
        self,
        batch_id: str,
        repo_full_name: str,
        status_str: str,
        last_step: str = "",
        pr_url: str | None = None,
        error_summary: str | None = None,
        usage_date: str | None = None,
    ) -> None:
        """Upsert a durable per-repository checkpoint with redacted error details."""
        day = usage_date or utc_today()
        now = time.time()
        safe_err = redact_secrets(error_summary or "")[:1000] if error_summary else None
        with self._tx() as conn:
            conn.execute(
                self._p(
                    """
                    INSERT INTO repo_checkpoints (
                        usage_date, repo_full_name, batch_id, status,
                        last_step, attempts, pr_url, error_summary, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                    ON CONFLICT(usage_date, repo_full_name) DO UPDATE SET
                        batch_id = excluded.batch_id,
                        status = excluded.status,
                        last_step = excluded.last_step,
                        attempts = repo_checkpoints.attempts + 1,
                        pr_url = COALESCE(excluded.pr_url, repo_checkpoints.pr_url),
                        error_summary = excluded.error_summary,
                        updated_at = excluded.updated_at
                    """
                ),
                (day, repo_full_name, batch_id, status_str, last_step, pr_url, safe_err, now),
            )

    def get_recent_batches(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent batch runs newest-first with decoded metadata."""
        with self._tx() as conn:
            rows = conn.execute(
                self._p(
                    """
                    SELECT batch_id, usage_date, status, started_at, finished_at, stopped_reason, metadata_json
                    FROM batch_runs
                    ORDER BY started_at DESC
                    LIMIT ?
                    """
                ),
                (max(1, min(limit, 100)),),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["metadata"] = json.loads(item.pop("metadata_json", "{}") or "{}")
            except Exception:  # noqa: BLE001
                item["metadata"] = {}
            result.append(item)
        return result

    def has_scheduled_batch_on_date(self, usage_date: str | None = None) -> bool:
        """Return True if a scheduler-triggered batch was already recorded for `usage_date`."""
        day = usage_date or utc_today()
        with self._tx() as conn:
            rows = conn.execute(
                self._p(
                    """
                    SELECT metadata_json
                    FROM batch_runs
                    WHERE usage_date = ?
                    """
                ),
                (day,),
            ).fetchall()
        for row in rows:
            raw = row["metadata_json"]
            try:
                meta = json.loads(raw or "{}")
            except Exception:  # noqa: BLE001
                continue
            if isinstance(meta, dict) and meta.get("trigger") == "scheduler":
                return True
        return False
