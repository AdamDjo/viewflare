import sqlite3

import pytest

from viewflare.db import SCHEMA_VERSION, connect, init_db, migrate, schema_version


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def test_first_run_creates_database_and_schema(tmp_path):
    db_path = tmp_path / "nested" / "viewflare.db"
    init_db(db_path)

    assert db_path.exists()
    conn = connect(db_path)
    assert schema_version(conn) == SCHEMA_VERSION
    assert {"channels", "accounts"} <= table_names(conn)
    conn.close()


def test_migrate_is_idempotent(tmp_path):
    db_path = tmp_path / "viewflare.db"
    init_db(db_path)
    init_db(db_path)

    conn = connect(db_path)
    assert migrate(conn) == SCHEMA_VERSION
    conn.close()


def test_newer_schema_is_refused(tmp_path):
    conn = connect(tmp_path / "viewflare.db")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        migrate(conn)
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


def test_failed_migration_leaves_no_partial_schema(tmp_path, monkeypatch):
    from viewflare import db

    broken = ["CREATE TABLE first (id INTEGER); CREATE TABLE broken (;"]
    monkeypatch.setattr(db, "MIGRATIONS", broken)
    monkeypatch.setattr(db, "SCHEMA_VERSION", len(broken))
    conn = connect(tmp_path / "viewflare.db")

    with pytest.raises(sqlite3.Error):
        db.migrate(conn)

    assert not conn.in_transaction
    assert schema_version(conn) == 0
    assert "first" not in table_names(conn)
    conn.close()


def test_migration_2_keeps_existing_accounts(tmp_path, monkeypatch):
    from viewflare import db

    db_path = tmp_path / "viewflare.db"
    monkeypatch.setattr(db, "SCHEMA_VERSION", 1)
    conn = connect(db_path)
    db.migrate(conn)
    channel_id = conn.execute("INSERT INTO channels (name) VALUES ('Old')").lastrowid
    conn.execute(
        "INSERT INTO accounts (channel_id, platform, platform_id, url) "
        "VALUES (?, 'youtube', 'UC1', 'https://youtube.com/channel/UC1')",
        (channel_id,),
    )
    conn.commit()
    monkeypatch.undo()

    assert db.migrate(conn) == SCHEMA_VERSION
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
