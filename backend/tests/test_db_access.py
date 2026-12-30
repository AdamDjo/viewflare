import database
import psycopg
import pytest

from viewflare.core.db import open_db, transaction


@pytest.fixture
def db_path():
    return database.APP_URL


def names(db_path):
    with open_db(db_path, database.OWNER) as conn:
        return [row["name"] for row in conn.execute("SELECT name FROM channels")]


def test_transaction_commits_and_leaves_the_connection_open(db_path):
    with open_db(db_path, database.OWNER) as conn:
        with transaction(conn):
            conn.execute("INSERT INTO channels (name) VALUES ('Kept')")
        assert not conn.in_transaction
        assert names(db_path) == ["Kept"]  # visible to another connection


def insert_then_fail(conn):
    with transaction(conn):
        conn.execute("INSERT INTO channels (name) VALUES ('Dropped')")
        raise RuntimeError("stop")


def test_transaction_rolls_back_on_error(db_path):
    with open_db(db_path, database.OWNER) as conn:
        with pytest.raises(RuntimeError):
            insert_then_fail(conn)
        assert not conn.in_transaction
    assert names(db_path) == []


def test_open_db_closes_after_use(closing_connections, db_path):
    with open_db(db_path, database.OWNER) as opened:
        pass
    with pytest.raises(psycopg.OperationalError):
        opened.execute("SELECT 1")


def test_open_db_closes_on_error(closing_connections, db_path):
    seen = []

    def use_then_fail():
        with open_db(db_path, database.OWNER) as conn:
            seen.append(conn)
            raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        use_then_fail()
    with pytest.raises(psycopg.OperationalError):
        seen[0].execute("SELECT 1")


def test_a_connection_closed_twice_is_not_shared_by_the_tests(db_path):
    conn = database.connect()
    conn.close()
    conn.close()

    first, second = database.connect(), database.connect()

    assert first is not second
    first.close()
    second.close()
