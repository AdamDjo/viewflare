"""The start of the app: a real one never falls back on the development database."""

from unittest.mock import Mock

import pytest

from viewflare import __main__ as entry


@pytest.mark.parametrize("value", [None, "", "  "])
def test_outside_development_the_database_must_be_named(monkeypatch, value):
    monkeypatch.delenv("VIEWFLARE_DATABASE_URL")
    if value is not None:
        monkeypatch.setenv("VIEWFLARE_DATABASE_URL", value)
    with pytest.raises(SystemExit, match="VIEWFLARE_DATABASE_URL"):
        entry.require_database_url()


def test_a_named_database_is_accepted(monkeypatch):
    monkeypatch.setenv("VIEWFLARE_DATABASE_URL", "postgresql://u@db/x")
    entry.require_database_url()


def test_reload_terminates_the_worker_without_ctrl_c(monkeypatch):
    old, new = Mock(), Mock()
    monkeypatch.setattr(entry, "get_subprocess", Mock(return_value=new))
    monkeypatch.setattr(entry.os, "kill", Mock(side_effect=AssertionError("no signal")))
    reloader = Mock(process=old)

    entry.restart_worker(reloader)

    old.terminate.assert_called_once()
    old.join.assert_called_once()
    new.start.assert_called_once()
    assert reloader.process is new
