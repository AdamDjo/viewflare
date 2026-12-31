"""One database per test run, with its schema built once and emptied before each test."""

import database
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from viewflare.core import db, roles
from viewflare.platforms import youtube


class Reused(db.Connection):
    """A connection the next test or request takes again once it is closed.

    Opening one through Docker takes milliseconds and leaves a port waiting for half a minute:
    without this, two runs in a row use up every port of the computer.
    """

    idle: dict[str, list["Reused"]] = {}
    conninfo: str

    def close(self) -> None:
        # Closing twice must not put it back twice: two holders would then share it.
        if self in self.idle.get(self.conninfo, []):
            return
        if self.closed or self.broken or self.in_transaction:
            super().close()
            return
        self.idle.setdefault(self.conninfo, []).append(self)


def create_database(name: str, template: str = "template1") -> None:
    assert name.startswith(database.PREFIX)
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')


def drop_database(name: str) -> None:
    assert name.startswith(database.PREFIX)
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def drop_role(name: str) -> None:
    assert name.startswith(database.PREFIX)
    with psycopg.connect(database.ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'DROP ROLE IF EXISTS "{name}"')


@pytest.fixture(scope="session")
def schema():
    """The test database with its schema; returns the function that empties it."""
    try:
        create_database(database.NAME)
    except psycopg.OperationalError:
        pytest.exit("The tests need PostgreSQL: run `npm run db` first.", returncode=1)
    try:
        db.init_db(database.URL, app_password=database.APP_PASSWORD)
        with db.open_db(database.URL, db.SYSTEM) as conn:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename != 'schema_migrations'"
                )
            ]
            sequences = [
                row[0]
                for row in conn.execute(
                    "SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'"
                )
            ]
        # DELETE is far quicker than TRUNCATE on the few rows of a test. Foreign keys cascade.
        empty = "".join(f"DELETE FROM {table};" for table in tables) + "".join(
            f"ALTER SEQUENCE {sequence} RESTART;" for sequence in sequences
        )
        with psycopg.connect(database.URL, autocommit=True) as cleaner:
            cleaner.execute("SET lock_timeout = '10s'")
            owner = (
                "INSERT INTO users (email, hashed_password, is_superuser, is_verified) "
                "VALUES ('owner@localhost', '!', true, true);"
            )
            yield lambda: cleaner.execute(empty + owner)
    finally:
        for conn in [c for idle in Reused.idle.values() for c in idle]:
            psycopg.Connection.close(conn)
        Reused.idle.clear()
        drop_database(database.NAME)
        drop_role(database.APP_ROLE)


@pytest.fixture
def closing_connections():
    """For a test about closing: its connections are really closed, none is reused."""
    return True


def assert_test_database(conninfo: str) -> None:
    assert conninfo_to_dict(conninfo)["dbname"].startswith(database.PREFIX), "not a test database"


@pytest.fixture(autouse=True)
def no_youtube(monkeypatch):
    """No test reaches the real YouTube API: one that forgets to fake it fails."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test called the real YouTube API")

    monkeypatch.setattr(youtube, "urlopen", refuse)


@pytest.fixture(autouse=True)
def own_database(schema, monkeypatch, request):
    """Every test starts with an empty database, and can reach no other one."""
    schema()
    monkeypatch.setenv("VIEWFLARE_DATABASE_URL", database.URL)
    # Every app of the tests uses the same login, whatever its secret key.
    monkeypatch.setattr(roles, "password_for", lambda _: database.APP_PASSWORD)
    connect = db.Connection.connect
    connect_reused = Reused.connect

    def only_test_databases(conninfo, **options):
        assert_test_database(conninfo)
        shared = conninfo in (database.URL, database.APP_URL)
        if not shared or "closing_connections" in request.fixturenames:
            return connect(conninfo, **options)
        if Reused.idle.get(conninfo):
            return Reused.idle[conninfo].pop()
        conn = connect_reused(conninfo, **options)
        conn.conninfo = conninfo
        return conn

    monkeypatch.setattr(db.Connection, "connect", only_test_databases)

    connect_async = psycopg.AsyncConnection.connect

    async def only_test_databases_async(conninfo, **options):  # accounts, through SQLAlchemy
        assert_test_database(conninfo)
        return await connect_async(conninfo, **options)

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", only_test_databases_async)


@pytest.fixture
def empty_database():
    """The URL of a database without any table, for the tests of the migrations."""
    name = f"{database.NAME}_empty"
    drop_database(name)
    create_database(name)
    yield f"{database.SERVER}/{name}"
    drop_database(name)
    drop_role(f"{name}_app")
