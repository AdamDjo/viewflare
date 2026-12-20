"""The development start never touches the real database."""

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
