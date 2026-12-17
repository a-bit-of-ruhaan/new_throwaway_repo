"""Repository-level stale lock guard for overlapping maintenance runs."""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RepositoryLock:
    repo_full_name: str
    owner_token: str
    db_path: str

    def __enter__(self) -> RepositoryLock:
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS repository_locks (
                    repo_full_name TEXT PRIMARY KEY,
                    owner_token TEXT NOT NULL,
                    acquired_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                )
                """
            )
            conn.commit()
            now = time.time()
            row = conn.execute(
                "SELECT owner_token, expires_at FROM repository_locks WHERE repo_full_name = ?",
                (self.repo_full_name,),
            ).fetchone()
            if row is not None and float(row[1]) > now:
                raise TimeoutError(
                    f"Repository '{self.repo_full_name}' is already locked by another maintenance run."
                )
            conn.execute(
                """
                INSERT INTO repository_locks (repo_full_name, owner_token, acquired_at, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(repo_full_name) DO UPDATE SET
                    owner_token=excluded.owner_token,
                    acquired_at=excluded.acquired_at,
                    expires_at=excluded.expires_at
                """,
                (self.repo_full_name, self.owner_token, now, now + 7200),
            )
            conn.commit()
        finally:
            conn.close()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "DELETE FROM repository_locks WHERE repo_full_name = ? AND owner_token = ?",
                (self.repo_full_name, self.owner_token),
            )
            conn.commit()
        finally:
            conn.close()


def repository_lock(db_path: str | Path, repo_full_name: str) -> RepositoryLock:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}-{time.time_ns()}"
    return RepositoryLock(repo_full_name=repo_full_name, owner_token=token, db_path=str(path))
