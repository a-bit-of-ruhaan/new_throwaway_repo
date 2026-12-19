"""Fair scheduling helpers for daily opted-in repository processing."""

from __future__ import annotations

from datetime import date, datetime, timezone


def fair_repository_order(repositories: list[str], schedule_date: date | None = None) -> list[str]:
    """Rotate allowlisted repositories deterministically by UTC date so no prefix is always first."""
    unique = list(dict.fromkeys(repo.strip() for repo in repositories if repo.strip()))
    if not unique:
        return []
    day = (schedule_date or datetime.now(timezone.utc).date()).toordinal()
    offset = day % len(unique)
    return unique[offset:] + unique[:offset]
