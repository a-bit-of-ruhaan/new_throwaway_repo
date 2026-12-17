"""Tests for deterministic fair repository scheduling."""

from datetime import date

from src.agent.scheduler import fair_repository_order


def test_fair_repository_order_rotates_by_day() -> None:
    repos = ["acme/one", "acme/two", "acme/three"]
    first = fair_repository_order(repos, date(2026, 1, 1))
    second = fair_repository_order(repos, date(2026, 1, 2))

    assert set(first) == set(repos)
    assert first != second
