"""SQLite-backed daily execution budget guardrails for PRs, tokens, and new repos."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class UsageSnapshot:
    """Point-in-time snapshot of daily agent resource consumption."""

    usage_date: str
    prs_opened: int = 0
    tokens_spent: int = 0
    repos_created: int = 0


class BudgetGuard:
    """Tracks and enforces daily limits on PRs opened, tokens spent, and repos created."""

    def __init__(
        self,
        max_prs: int = 3,
        max_tokens: int = 100_000,
        max_repos: int = 1,
        db_path: Path | str | None = None,
    ) -> None:
        if max_prs < 0:
            raise ValueError("max_prs must be non-negative.")
        if max_tokens < 0:
            raise ValueError("max_tokens must be non-negative.")
        if max_repos < 0:
            raise ValueError("max_repos must be non-negative.")

        self.max_prs: int = max_prs
        self.max_tokens: int = max_tokens
        self.max_repos: int = max_repos
        self.db_path: str = str(db_path) if db_path is not None else ":memory:"
        self._mem_conn: sqlite3.Connection | None = (
            sqlite3.connect(":memory:") if self.db_path == ":memory:" else None
        )
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @staticmethod
    def _today_utc() -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def _connect(self) -> tuple[sqlite3.Connection, bool]:
        if self._mem_conn is not None:
            return self._mem_conn, False
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn, True

    def _init_db(self) -> None:
        conn, should_close = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_usage (
                    usage_date TEXT PRIMARY KEY,
                    prs_opened INTEGER NOT NULL DEFAULT 0,
                    tokens_spent INTEGER NOT NULL DEFAULT 0,
                    repos_created INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            cursor = conn.execute("PRAGMA table_info(daily_usage)")
            columns = {row[1] for row in cursor.fetchall()}
            if "repos_created" not in columns:
                conn.execute(
                    "ALTER TABLE daily_usage ADD COLUMN repos_created INTEGER NOT NULL DEFAULT 0"
                )
            conn.commit()
        finally:
            if should_close:
                conn.close()

    def _ensure_today_row(self, conn: sqlite3.Connection, usage_date: str) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO daily_usage (usage_date, prs_opened, tokens_spent, repos_created)
            VALUES (?, 0, 0, 0)
            """,
            (usage_date,),
        )

    def snapshot(self, usage_date: str | None = None) -> UsageSnapshot:
        """Return current `UsageSnapshot` for `usage_date` (UTC today by default)."""
        target_date = usage_date or self._today_utc()
        conn, should_close = self._connect()
        try:
            self._ensure_today_row(conn, target_date)
            conn.commit()
            row = conn.execute(
                """
                SELECT usage_date, prs_opened, tokens_spent, repos_created
                FROM daily_usage
                WHERE usage_date = ?
                """,
                (target_date,),
            ).fetchone()
            assert row is not None
            return UsageSnapshot(
                usage_date=str(row[0]),
                prs_opened=int(row[1]),
                tokens_spent=int(row[2]),
                repos_created=int(row[3]),
            )
        finally:
            if should_close:
                conn.close()

    @property
    def prs_opened(self) -> int:
        """Return total number of PRs recorded today."""
        return self.snapshot().prs_opened

    @property
    def remaining_prs(self) -> int:
        """Return remaining PR quota for today."""
        return max(0, self.max_prs - self.prs_opened)

    @property
    def tokens_spent(self) -> int:
        """Return total LLM tokens recorded today."""
        return self.snapshot().tokens_spent

    @property
    def remaining_tokens(self) -> int:
        """Return remaining LLM token budget for today."""
        return max(0, self.max_tokens - self.tokens_spent)

    @property
    def repos_created(self) -> int:
        """Return total new repositories created today."""
        return self.snapshot().repos_created

    @property
    def remaining_repos(self) -> int:
        """Return remaining new repository quota for today."""
        return max(0, self.max_repos - self.repos_created)

    def can_open_pr(self) -> bool:
        """Return True if another PR can be opened under today's budget."""
        return self.prs_opened < self.max_prs

    def reserve_pr(self, count: int = 1) -> bool:
        """Atomically reserve PR quota with a conditional SQLite update."""
        if count < 0:
            raise ValueError("count must be non-negative.")
        if count == 0:
            return True
        target_date = self._today_utc()
        conn, should_close = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._ensure_today_row(conn, target_date)
            row = conn.execute(
                "SELECT prs_opened FROM daily_usage WHERE usage_date = ?",
                (target_date,),
            ).fetchone()
            used = int(row[0]) if row else 0
            if used + count > self.max_prs:
                conn.rollback()
                return False
            conn.execute(
                "UPDATE daily_usage SET prs_opened = prs_opened + ? WHERE usage_date = ?",
                (count, target_date),
            )
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            if should_close:
                conn.close()

    def release_pr_reservation(self, count: int = 1) -> None:
        """Release an unused or rolled-back PR reservation."""
        if count < 0:
            raise ValueError("count must be non-negative.")
        target_date = self._today_utc()
        conn, should_close = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE daily_usage
                SET prs_opened = MAX(0, prs_opened - ?)
                WHERE usage_date = ?
                """,
                (count, target_date),
            )
            conn.commit()
        finally:
            if should_close:
                conn.close()

    def record_pr(self, count: int = 1) -> None:
        """Record newly created pull requests."""
        if count < 0:
            raise ValueError("count must be non-negative.")
        target_date = self._today_utc()
        conn, should_close = self._connect()
        try:
            self._ensure_today_row(conn, target_date)
            conn.execute(
                "UPDATE daily_usage SET prs_opened = prs_opened + ? WHERE usage_date = ?",
                (count, target_date),
            )
            conn.commit()
        finally:
            if should_close:
                conn.close()

    def can_spend_tokens(self, estimated_tokens: int = 0) -> bool:
        """Return True if spending `estimated_tokens` stays within `max_tokens`."""
        if estimated_tokens < 0:
            raise ValueError("estimated_tokens must be non-negative.")
        return (self.tokens_spent + estimated_tokens) <= self.max_tokens

    def record_tokens(self, tokens_used: int) -> None:
        """Record actual LLM tokens consumed."""
        if tokens_used < 0:
            raise ValueError("tokens_used must be non-negative.")
        target_date = self._today_utc()
        conn, should_close = self._connect()
        try:
            self._ensure_today_row(conn, target_date)
            conn.execute(
                "UPDATE daily_usage SET tokens_spent = tokens_spent + ? WHERE usage_date = ?",
                (tokens_used, target_date),
            )
            conn.commit()
        finally:
            if should_close:
                conn.close()

    def can_create_repo(self) -> bool:
        """Return True if another repository can be created under today's budget."""
        return self.repos_created < self.max_repos

    def record_repo(self, count: int = 1) -> None:
        """Record newly created repositories."""
        if count < 0:
            raise ValueError("count must be non-negative.")
        target_date = self._today_utc()
        conn, should_close = self._connect()
        try:
            self._ensure_today_row(conn, target_date)
            conn.execute(
                "UPDATE daily_usage SET repos_created = repos_created + ? WHERE usage_date = ?",
                (count, target_date),
            )
            conn.commit()
        finally:
            if should_close:
                conn.close()
