import sqlite3

import pytest

from viewflare.core import db
from viewflare.core.db import MIGRATIONS, Migration, applied_names, connect, init_db, migrate


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def test_first_run_creates_database_and_schema(tmp_path):
    db_path = tmp_path / "nested" / "viewflare.db"
    init_db(db_path)

    assert db_path.exists()
    conn = connect(db_path)
    assert applied_names(conn) == {m.name for m in MIGRATIONS}
    assert {"channels", "accounts"} <= table_names(conn)
    conn.close()


def test_migrate_is_idempotent(tmp_path):
    db_path = tmp_path / "viewflare.db"
    init_db(db_path)
    init_db(db_path)

    conn = connect(db_path)
    assert migrate(conn) == []
    conn.close()


def test_newer_schema_is_refused(tmp_path):
    init_db(tmp_path / "viewflare.db")
    conn = connect(tmp_path / "viewflare.db")
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_from_the_future')")
    conn.commit()
    with pytest.raises(RuntimeError, match="newer"):
        migrate(conn)
    conn.close()


def test_legacy_version_above_the_known_migrations_is_refused(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    conn.execute(f"PRAGMA user_version = {len(db.LEGACY_NAMES) + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        migrate(conn)
    assert "schema_migrations" not in table_names(conn)
    conn.close()


def test_account_is_unique_per_platform_id(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    migrate(conn)
    conn.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC123')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC123')")
    conn.close()


def test_deleting_a_channel_keeps_its_accounts(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    migrate(conn)
    channel_id = conn.execute("INSERT INTO channels (name) VALUES ('Test')").lastrowid
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id) VALUES (?, 'youtube', 'UC1')",
        (channel_id,),
    )
    conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))

    row = conn.execute("SELECT channel_id FROM accounts WHERE platform_id = 'UC1'").fetchone()
    assert row is not None
    assert row["channel_id"] is None
    conn.close()


def test_failed_migration_leaves_no_partial_schema(tmp_path):
    broken = [Migration("0001_broken", "CREATE TABLE first (id INTEGER); CREATE TABLE broken (;")]
    conn = connect(tmp_path / "viewflare.db")

    with pytest.raises(sqlite3.Error):
        migrate(conn, broken)

    assert not conn.in_transaction
    assert applied_names(conn) == set()
    assert "first" not in table_names(conn)
    conn.close()


def test_migration_2_keeps_existing_accounts(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    migrate(conn, MIGRATIONS[:1])
    channel_id = conn.execute("INSERT INTO channels (name) VALUES ('Old')").lastrowid
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, url) "
        "VALUES (?, 'youtube', 'UC1', 'https://youtube.com/channel/UC1')",
        (channel_id,),
    )
    conn.commit()

    assert migrate(conn)[0] == "0002_youtube_details_handles"
    row = conn.execute("SELECT channel_id, platform_id, handle, url FROM accounts").fetchone()
    assert tuple(row) == (channel_id, "UC1", None, "https://youtube.com/channel/UC1")
    conn.close()


def test_pending_account_needs_a_handle_and_is_unique(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    migrate(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO accounts (platform) VALUES ('tiktok')")
    conn.execute("INSERT INTO accounts (platform, handle) VALUES ('tiktok', '@a')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO accounts (platform, handle) VALUES ('tiktok', '@a')")
    conn.close()


def legacy_database(path, version: int) -> sqlite3.Connection:
    """A database as the numbered migrations left it: SQL applied, `user_version` set."""
    conn = sqlite3.connect(path)
    for migration in MIGRATIONS[:version]:
        conn.executescript(migration.sql)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    return conn


def test_migrations_are_found_sorted_and_the_legacy_names_come_first():
    names = [migration.name for migration in MIGRATIONS]
    assert names == sorted(names)
    assert names[: len(db.LEGACY_NAMES)] == list(db.LEGACY_NAMES)
    assert all(db.NAME_PATTERN.match(n) for n in names[len(db.LEGACY_NAMES) :])


def test_database_at_the_latest_old_version_runs_only_new_files_and_keeps_its_data(tmp_path):
    path = tmp_path / "viewflare.db"
    old = legacy_database(path, len(db.LEGACY_NAMES))
    old.execute("INSERT INTO channels (name) VALUES ('Lore')")
    old.execute("INSERT INTO accounts (platform, platform_id) VALUES ('youtube', 'UC1')")
    old.commit()
    old.close()

    init_db(path)

    conn = connect(path)
    assert applied_names(conn) == {migration.name for migration in MIGRATIONS}
    assert conn.execute("SELECT name FROM channels").fetchone()[0] == "Lore"
    assert conn.execute("SELECT platform_id FROM accounts").fetchone()[0] == "UC1"
    assert migrate(conn) == []
    conn.close()


def test_database_at_an_older_version_runs_only_the_missing_migrations(tmp_path):
    path = tmp_path / "viewflare.db"
    old = legacy_database(path, 5)
    old.execute("INSERT INTO channels (name) VALUES ('Lore')")
    old.commit()
    old.close()

    conn = connect(path)
    applied = migrate(conn)

    assert applied == list(db.LEGACY_NAMES[5:]) + [
        m.name for m in MIGRATIONS if m.name not in db.LEGACY_NAMES
    ]
    assert conn.execute("SELECT name FROM channels").fetchone()[0] == "Lore"
    assert applied_names(conn) == {m.name for m in MIGRATIONS}
    conn.close()


def test_carrying_over_twice_changes_nothing(tmp_path):
    path = tmp_path / "viewflare.db"
    legacy_database(path, 8).close()
    conn = connect(path)
    migrate(conn)
    before = conn.execute("SELECT name, applied_at FROM schema_migrations ORDER BY name").fetchall()

    assert migrate(conn) == []
    after = conn.execute("SELECT name, applied_at FROM schema_migrations ORDER BY name").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]
    conn.close()


def test_a_new_migration_file_runs_after_the_existing_ones(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id INTEGER);")]
    migrate(conn, MIGRATIONS)

    assert migrate(conn, extra) == ["20991231_2359_extra"]
    assert "extra" in table_names(conn)
    conn.close()


def test_dev_mode_logs_other_branches_migrations_and_applies_its_own(tmp_path, caplog):
    conn = connect(tmp_path / "viewflare.db")
    migrate(conn, MIGRATIONS)
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_other_branch')")
    conn.commit()
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id INTEGER);")]

    with caplog.at_level("WARNING", logger="viewflare.core.db"):
        assert migrate(conn, extra, dev_mode=True) == ["20991231_2359_extra"]

    assert "29990101_0000_other_branch" in caplog.text
    assert "extra" in table_names(conn)
    assert "29990101_0000_other_branch" in applied_names(conn)
    conn.close()


def test_without_dev_mode_other_branches_migrations_still_stop_the_app(tmp_path):
    init_db(tmp_path / "viewflare.db")
    conn = connect(tmp_path / "viewflare.db")
    conn.execute("INSERT INTO schema_migrations (name) VALUES ('29990101_0000_other_branch')")
    conn.commit()
    with pytest.raises(RuntimeError, match="unknown migrations: 29990101_0000_other_branch"):
        migrate(conn, dev_mode=False)
    conn.close()


@pytest.mark.parametrize("dev_mode", [False, True])
def test_an_applied_migration_never_runs_twice(tmp_path, dev_mode):
    conn = connect(tmp_path / "viewflare.db")
    # Would fail if run again: the table already exists.
    extra = [*MIGRATIONS, Migration("20991231_2359_extra", "CREATE TABLE extra (id INTEGER);")]
    migrate(conn, extra, dev_mode=dev_mode)
    # Back on a branch without it, then on a branch with it again.
    assert migrate(conn, MIGRATIONS, dev_mode=True) == []
    assert migrate(conn, extra, dev_mode=dev_mode) == []
    conn.close()
