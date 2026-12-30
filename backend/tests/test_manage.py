"""Rename, move, archive and restore: the account row and its history never change."""

from fastapi.testclient import TestClient

from viewflare.app import create_app
from viewflare.core.config import Settings
from viewflare.core.db import connect


def make_client(tmp_path) -> TestClient:
    app = create_app(Settings(db_path=tmp_path / "viewflare.db"))
    return TestClient(app, base_url="http://localhost")


def add_channel(client: TestClient, name: str, tiktok: str) -> dict:
    response = client.post(
        "/api/channels", json={"name": name, "tiktok_url": f"tiktok.com/@{tiktok}"}
    )
    assert response.status_code == 201
    return response.json()


def account_rows(tmp_path) -> list[tuple]:
    """Each account's identity: what statistics will be keyed on."""
    conn = connect(tmp_path / "viewflare.db")
    rows = conn.execute(
        "SELECT id, platform, platform_id, handle, created_at FROM accounts ORDER BY id"
    ).fetchall()
    conn.close()
    return [tuple(row) for row in rows]


def test_rename_channel(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        before = account_rows(tmp_path)
        response = client.patch(f"/api/channels/{channel['id']}", json={"name": "  WoW Lore "})
        listed = client.get("/api/channels").json()

    assert response.status_code == 200
    assert response.json()["name"] == "WoW Lore"
    assert [c["name"] for c in listed] == ["WoW Lore"]
    assert listed[0]["accounts"] == channel["accounts"]
    assert account_rows(tmp_path) == before


def test_rename_needs_a_name(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        blank = client.patch(f"/api/channels/{channel['id']}", json={"name": "   "})
        long = client.patch(f"/api/channels/{channel['id']}", json={"name": "x" * 101})
    assert blank.status_code == 422
    assert blank.json()["detail"]["field"] == "name"
    assert long.status_code == 422


def test_unknown_channel_and_account_are_404(tmp_path):
    with make_client(tmp_path) as client:
        assert client.patch("/api/channels/99", json={"name": "X"}).status_code == 404
        assert client.patch("/api/accounts/99", json={"archived": True}).status_code == 404


def test_move_account_to_another_channel(tmp_path):
    with make_client(tmp_path) as client:
        first = add_channel(client, "First", "clips")
        second = add_channel(client, "Second", "shorts")
        account = first["accounts"][0]
        before = account_rows(tmp_path)

        response = client.patch(f"/api/accounts/{account['id']}", json={"channel_id": second["id"]})
        listed = {c["name"]: c for c in client.get("/api/channels").json()}

    assert response.status_code == 200
    assert response.json()["channel_id"] == second["id"]
    assert listed["First"]["accounts"] == []
    assert [a["handle"] for a in listed["Second"]["accounts"]] == ["@clips", "@shorts"]
    assert account_rows(tmp_path) == before


def test_move_to_unknown_or_archived_channel_is_refused(tmp_path):
    with make_client(tmp_path) as client:
        first = add_channel(client, "First", "clips")
        old = add_channel(client, "Old", "old")
        client.patch(f"/api/channels/{old['id']}", json={"archived": True})
        account_id = first["accounts"][0]["id"]

        unknown = client.patch(f"/api/accounts/{account_id}", json={"channel_id": 99})
        archived = client.patch(f"/api/accounts/{account_id}", json={"channel_id": old["id"]})
        listed = client.get("/api/channels").json()

    assert unknown.status_code == 404
    assert archived.status_code == 409
    assert archived.json()["detail"]["field"] == "channel_id"
    assert listed[0]["accounts"][0]["id"] == account_id


def test_archive_and_restore_account(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        account_id = channel["accounts"][0]["id"]
        before = account_rows(tmp_path)

        archived = client.patch(f"/api/accounts/{account_id}", json={"archived": True})
        hidden = client.get("/api/channels").json()
        everything = client.get("/api/channels", params={"include_archived": True}).json()
        restored = client.patch(f"/api/accounts/{account_id}", json={"archived": False})
        shown = client.get("/api/channels").json()

    assert archived.json()["archived_at"] is not None
    assert archived.json()["channel_id"] == channel["id"]
    assert hidden[0]["accounts"] == []
    assert everything[0]["accounts"][0]["id"] == account_id
    assert restored.json()["archived_at"] is None
    assert shown[0]["accounts"][0]["id"] == account_id
    assert account_rows(tmp_path) == before


def test_archive_twice_keeps_the_first_date(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        conn = connect(tmp_path / "viewflare.db")
        conn.execute("UPDATE channels SET archived_at = '2026-01-01 00:00:00'")
        conn.commit()
        conn.close()
        again = client.patch(f"/api/channels/{channel['id']}", json={"archived": True})
    assert again.json()["archived_at"] == "2026-01-01 00:00:00"


def test_archive_and_restore_channel(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        before = account_rows(tmp_path)

        archived = client.patch(f"/api/channels/{channel['id']}", json={"archived": True})
        active = client.get("/api/channels").json()
        everything = client.get("/api/channels", params={"include_archived": True}).json()
        restored = client.patch(f"/api/channels/{channel['id']}", json={"archived": False})

    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    assert active == []
    assert everything[0]["accounts"] == channel["accounts"]
    assert restored.json()["archived_at"] is None
    assert restored.json()["accounts"] == channel["accounts"]
    assert account_rows(tmp_path) == before


def test_account_of_archived_channel_still_cannot_join_another(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        client.patch(f"/api/channels/{channel['id']}", json={"archived": True})
        again = client.post("/api/channels", json={"name": "New", "tiktok_url": "tiktok.com/@lore"})
    assert again.status_code == 409


def test_adding_an_archived_orphan_account_restores_it(tmp_path):
    with make_client(tmp_path) as client:
        conn = connect(tmp_path / "viewflare.db")
        account_id = conn.execute(
            "INSERT INTO accounts (platform, handle, archived_at) "
            "VALUES ('tiktok', '@lore', datetime('now'))"
        ).lastrowid
        conn.commit()
        conn.close()
        channel = add_channel(client, "Lore", "lore")
    assert [(a["id"], a["archived_at"]) for a in channel["accounts"]] == [(account_id, None)]


def set_unread(tmp_path, channel_id: int) -> None:
    conn = connect(tmp_path / "viewflare.db")
    with conn:
        conn.execute(
            "UPDATE channels SET emails_unread = 4, emails_checked_at = '2026-12-06T10:00:00Z' "
            "WHERE id = ?",
            (channel_id,),
        )
    conn.close()


def unread_columns(tmp_path, channel_id: int) -> tuple:
    conn = connect(tmp_path / "viewflare.db")
    row = conn.execute(
        "SELECT emails_unread, emails_checked_at FROM channels WHERE id = ?", (channel_id,)
    ).fetchone()
    conn.close()
    return tuple(row)


def test_add_change_and_remove_the_channel_email(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        url = f"/api/channels/{channel['id']}"
        before = account_rows(tmp_path)

        added = client.patch(url, json={"email_alias": " media.lore@example.com "})
        set_unread(tmp_path, channel["id"])
        changed = client.patch(url, json={"email_alias": "other@example.com"})
        set_unread(tmp_path, channel["id"])
        removed = client.patch(url, json={"email_alias": ""})

    assert added.json()["email_alias"] == "media.lore@example.com"
    assert changed.json()["email_alias"] == "other@example.com"
    assert removed.json()["email_alias"] is None
    # The old count is dropped each time, so it never shows for the wrong address.
    assert unread_columns(tmp_path, channel["id"]) == (None, None)
    assert account_rows(tmp_path) == before


def test_other_changes_keep_the_unread_count(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        client.patch(f"/api/channels/{channel['id']}", json={"email_alias": "a@example.com"})
        set_unread(tmp_path, channel["id"])
        client.patch(f"/api/channels/{channel['id']}", json={"name": "Lore 2"})
    assert unread_columns(tmp_path, channel["id"])[0] == 4


def test_invalid_channel_email_is_refused(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        url = f"/api/channels/{channel['id']}"
        client.patch(url, json={"email_alias": "keep@example.com"})
        bad = client.patch(url, json={"email_alias": "not an email"})
        kept = client.get("/api/channels").json()[0]

    assert bad.status_code == 422
    assert bad.json()["detail"] == {
        "field": "email_alias",
        "message": "This is not an email address.",
    }
    assert kept["email_alias"] == "keep@example.com"


def test_email_suggestion_comes_from_the_description(tmp_path):
    with make_client(tmp_path) as client:
        channel = add_channel(client, "Lore", "lore")
        assert client.get("/api/channels").json()[0]["email_suggestion"] is None
        conn = connect(tmp_path / "viewflare.db")
        with conn:
            conn.execute(
                "UPDATE channels SET description = ? WHERE id = ?",
                ("WoW stories. Business: (contact@lore.example.com), or hi@x.io", channel["id"]),
            )
        conn.close()
        listed = client.get("/api/channels").json()[0]

    assert listed["email_suggestion"] == "contact@lore.example.com"
