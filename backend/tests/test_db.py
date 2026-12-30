"""The schema and the migration runner, each on a database of its own."""

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from viewflare.core import db
from viewflare.core.db import (
    MIGRATIONS,
    Migration,
    applied_names,
    connect,
    init_db,
    migrate,
    transaction,
)


def table_names(conn: db.Connection) -> set[str]:
    rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    return {row[0] for row in rows}


@pytest.fixture
def conn(empty_database):
    connection = connect(empty_database)
    yield connection
    connection.close()


def migrate_for_a_user(conn: db.Connection) -> None:
    """Every row of a user's data names one: the owner, as whom the connection then works."""
    migrate(conn)
    owner = conn.execute(
        "INSERT INTO users (email, hashed_password, is_superuser, is_verified)"
        " VALUES ('owner@example.com', 'x', true, true) RETURNING id"
    ).fetchone()[0]
    db.act_for(conn, owner)


def test_first_run_creates_the_schema(empty_database, conn):
    init_db(empty_database)

    assert applied_names(conn) == {m.name for m in MIGRATIONS}
    assert {"channels", "accounts"} <= table_names(conn)


def test_migrate_is_idempotent(empty_database, conn):
    init_db(empty_database)
    init_db(empty_database)

    assert migrate(conn) == []


def test_two_starts_at_once_apply_each_migration_once(empty_database):
    def start() -> list[str]:
        with db.open_db(empty_database, db.SYSTEM) as conn:
            return migrate(conn)

    with ThreadPoolExecutor(4) as pool:
        applied = [name for names in pool.map(lambda _: start(), range(4)) for name in names]

    assert applied == [m.name for m in MIGRATIONS]


def test_a_nul_character_from_a_platform_is_left_out(conn):
    migrate_for_a_user(conn)
    with transaction(conn):
        conn.executemany("INSERT INTO channels (name) VALUES (%s)", [("a\x00b",)])
    row = conn.execute(
        "SELECT name FROM channels WHERE name = ANY(%s::text[])", (["a\x00b", "ab"],)
    )
    assert row.fetchone()["name"] == "ab"


def test_newer_schema_is_refused(conn):
    migrate(conn)
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_from_the_future')")
    with pytest.raises(RuntimeError, match="newer"):
        migrate(conn)


def test_account_is_unique_per_platform_id(conn):
    migrate_for_a_user(conn)
    conn.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC123')")
    with pytest.raises(psycopg.IntegrityError):
        conn.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC123')")


def test_deleting_a_channel_keeps_its_accounts(conn):
    migrate_for_a_user(conn)
    channel_id = conn.execute(
        "INSERT INTO channels (name) VALUES ('Test') RETURNING id"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (%s, 'youtube', 'UC1')",
        (channel_id,),
    )
    conn.execute("DELETE FROM channels WHERE id = %s", (channel_id,))

    row = conn.execute("SELECT channel_id FROM accounts WHERE platform_id = 'UC1'").fetchone()
    assert row is not None
    assert row["channel_id"] is None


def test_failed_migration_leaves_no_partial_schema(conn):
    broken = [Migration("0001_broken", "CREATE TABLE first (id int); CREATE TABLE broken (;")]

    with pytest.raises(psycopg.Error):
        migrate(conn, broken)

    assert not conn.in_transaction
    assert applied_names(conn) == set()
    assert "first" not in table_names(conn)


def test_pending_account_needs_a_handle_and_is_unique(conn):
    migrate_for_a_user(conn)
    with pytest.raises(psycopg.IntegrityError):
        conn.execute("INSERT INTO accounts (platform) VALUES ('tiktok')")
    conn.execute("INSERT INTO accounts (platform, handle) VALUES ('tiktok', '@a')")
    with pytest.raises(psycopg.IntegrityError):
        conn.execute("INSERT INTO accounts (platform, handle) VALUES ('tiktok', '@a')")


def test_migrations_are_found_sorted_and_well_named():
    names = [migration.name for migration in MIGRATIONS]
    assert names == sorted(names)
    assert all(db.NAME_PATTERN.match(n) for n in names)


def test_a_new_migration_file_runs_after_the_existing_ones(conn):
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id int);")]
    migrate(conn, MIGRATIONS)

    assert migrate(conn, extra) == ["20991231_2359_extra"]
    assert "extra" in table_names(conn)


def test_dev_mode_logs_other_branches_migrations_and_applies_its_own(conn, caplog):
    migrate(conn, MIGRATIONS)
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_other_branch')")
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id int);")]

    with caplog.at_level("WARNING", logger="viewflare.core.db"):
        assert migrate(conn, extra, dev_mode=True) == ["20991231_2359_extra"]

    assert "29990101_0000_other_branch" in caplog.text
    assert "extra" in table_names(conn)
    assert "29990101_0000_other_branch" in applied_names(conn)


def test_without_dev_mode_other_branches_migrations_still_stop_the_app(conn):
    migrate(conn)
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_other_branch')")
    with pytest.raises(RuntimeError, match="unknown migrations: 29990101_0000_other_branch"):
        migrate(conn, dev_mode=False)


@pytest.mark.parametrize("dev_mode", [False, True])
def test_an_applied_migration_never_runs_twice(conn, dev_mode):
    # Would fail if run again: the table already exists.
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id int);")]
    migrate(conn, extra, dev_mode=dev_mode)
    # Back on a branch without it, then on a branch with it again.
    assert migrate(conn, MIGRATIONS, dev_mode=True) == []
    assert migrate(conn, extra, dev_mode=dev_mode) == []
