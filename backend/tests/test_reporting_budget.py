"""Reporting's rate limit and backoff are shared between users and connections."""

import database
import pytest

from viewflare.core import reporting


def test_reporting_budget_is_shared_by_every_connection(monkeypatch):
    monkeypatch.setattr(reporting, "CALLS_PER_WINDOW", 2)
    for _ in range(2):
        with database.connect() as conn, reporting.shared_budget(conn):
            reporting.reserve()
    with database.connect() as conn, reporting.shared_budget(conn):
        with pytest.raises(reporting.Deferred):
            reporting.reserve()
        conn.execute("UPDATE reporting_usage SET window_at = now() - interval '1 minute'")
        reporting.reserve()


def test_a_repeated_rate_limit_extends_the_pause():
    with database.connect() as conn, reporting.shared_budget(conn):
        reporting.reserve()
        with pytest.raises(reporting.Deferred):
            reporting.back_off()
    with database.connect() as conn, reporting.shared_budget(conn):
        with pytest.raises(reporting.Deferred):
            reporting.reserve()
        conn.execute("UPDATE reporting_usage SET retry_at = now() - interval '1 second'")
        reporting.reserve()
        with pytest.raises(reporting.Deferred):
            reporting.back_off()
        (failures, delay) = conn.execute(
            "SELECT failures, extract(epoch FROM retry_at - now()) FROM reporting_usage"
        ).fetchone()
        assert failures == 2 and 119 < delay <= 120
