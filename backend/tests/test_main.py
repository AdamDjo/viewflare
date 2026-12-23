"""The development start never touches the real database."""

from unittest.mock import Mock

import pytest

from viewflare import __main__ as entry


@pytest.mark.parametrize(
    ("value", "expected"), [(None, "data/dev.db"), ("", "data/dev.db"), ("x.db", "x.db")]
)
def test_development_database(monkeypatch, tmp_path, value, expected):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("VIEWFLARE_DB_PATH", value or "")
    if value is None:
        monkeypatch.delenv("VIEWFLARE_DB_PATH")
    entry.use_dev_database()
    assert entry.os.environ["VIEWFLARE_DB_PATH"] == expected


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
