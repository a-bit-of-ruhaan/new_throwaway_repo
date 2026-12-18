"""Repository-level atomic lock guard for overlapping maintenance runs."""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RepositoryLock:
    """Atomic SQLite WAL repository lock with lease renewal."""

    repo_full_name: str
    owner_token: str
    db_path: str
    ttl_seconds: int = 900

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    @staticmethod
    def _ensure_table(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS repository_locks (
                repo_full_name TEXT PRIMARY KEY,
                owner_token TEXT NOT NULL,
                acquired_at DOUBLE PRECISION NOT NULL,
                expires_at DOUBLE PRECISION NOT NULL,
                heartbeat_at DOUBLE PRECISION NOT NULL DEFAULT 0
            )
            """
        )
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(repository_locks)").fetchall()
        }
        if "heartbeat_at" not in cols:
            conn.execute(
                "ALTER TABLE repository_locks ADD COLUMN heartbeat_at REAL NOT NULL DEFAULT 0"
            )

    def __enter__(self) -> RepositoryLock:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            self._ensure_table(conn)
            now = time.time()
            expires = now + self.ttl_seconds
            cur = conn.execute(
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
                """,
                (self.repo_full_name, self.owner_token, now, expires, now),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK;")
                raise TimeoutError(
                    f"Repository '{self.repo_full_name}' is already locked by another maintenance run."
                )
            conn.execute("COMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()
        return self

    def renew(self, ttl_seconds: int | None = None) -> bool:
        """Extend the active lock lease; returns False if ownership was lost."""
        effective_ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                """
                UPDATE repository_locks
                SET expires_at = ?, heartbeat_at = ?
                WHERE repo_full_name = ? AND owner_token = ?
                """,
                (now + effective_ttl, now, self.repo_full_name, self.owner_token),
            )
            conn.execute("COMMIT;")
            return cur.rowcount == 1
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "DELETE FROM repository_locks WHERE repo_full_name = ? AND owner_token = ?",
                (self.repo_full_name, self.owner_token),
            )
            conn.execute("COMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()


def repository_lock(
    db_path: str | Path,
    repo_full_name: str,
    ttl_seconds: int = 900,
) -> RepositoryLock:
    """Create an atomic `RepositoryLock` context manager."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}-{time.time_ns()}"
    return RepositoryLock(
        repo_full_name=repo_full_name,
        owner_token=token,
        db_path=str(path),
        ttl_seconds=ttl_seconds,
    )
