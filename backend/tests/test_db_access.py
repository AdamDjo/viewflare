import sqlite3

import pytest

from viewflare.db import init_db, open_db, transaction


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "viewflare.db"
    init_db(path)
    return path


def names(db_path):
    with open_db(db_path) as conn:
        return [row["name"] for row in conn.execute("SELECT name FROM channels")]


def test_transaction_commits_and_leaves_the_connection_open(db_path):
    with open_db(db_path) as conn:
        with transaction(conn):
            conn.execute("INSERT INTO channels (name) VALUES ('Kept')")
        assert not conn.in_transaction
        assert names(db_path) == ["Kept"]  # visible to another connection


def test_transaction_rolls_back_on_error(db_path):
    with open_db(db_path) as conn:
        with pytest.raises(RuntimeError), transaction(conn):
            conn.execute("INSERT INTO channels (name) VALUES ('Dropped')")
            raise RuntimeError("stop")
        assert not conn.in_transaction
    assert names(db_path) == []


@pytest.mark.parametrize("fails", [False, True])
def test_open_db_always_closes(db_path, fails):
    try:
        with open_db(db_path) as conn:
            if fails:
                raise RuntimeError("stop")
    except RuntimeError:
        pass
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
