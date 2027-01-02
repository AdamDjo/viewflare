"""The Inbox: newest unread emails read on demand through a fake IMAP server, and the counts."""

import logging

import database
import pytest
from fastapi.testclient import TestClient
from test_emails import FAKE_PASSWORD, SETTINGS, FakeImap, message, setup_channels, unread

from viewflare.app import create_app
from viewflare.core import features
from viewflare.core.config import Settings
from viewflare.inbox import comments, emails


@pytest.fixture(autouse=True)
def fake_imap(monkeypatch):
    FakeImap.inbox, FakeImap.instances, FakeImap.fail_login = [], [], False
    monkeypatch.setattr(emails.imaplib, "IMAP4_SSL", FakeImap)
    return FakeImap


def read(conn, settings=SETTINGS):
    return emails.inbox(conn, settings, emails.Reader())


def test_lists_sender_subject_and_date_newest_first_across_channels(tmp_path, fake_imap):
    conn, lore, raid, plain = setup_channels(tmp_path)
    fake_imap.inbox = [
        message(
            To="lore.media@example.com",
            From="Sam <sam@example.org>",
            Subject="Older",
            Date="Mon, 07 Dec 2026 10:00:00 +0100",
        ),
        message(
            To="raid.media@example.com",
            From="kim@example.org",
            Subject="Newer",
            Date="Tue, 08 Dec 2026 10:00:00 +0000",
        ),
        message(To="someone@else.org", Subject="Not for a channel"),
    ]
    found = read(conn)
    assert found["state"] == "ok" and found["error"] is None
    assert found["emails"] == [
        {
            "channel_id": raid,
            "sender": "kim@example.org",
            "subject": "Newer",
            "date": "2026-12-08T10:00:00Z",
        },
        {"channel_id": lore, "sender": "Sam", "subject": "Older", "date": "2026-12-07T09:00:00Z"},
    ]
    states = {c["id"]: (c["state"], c["unread"]) for c in found["channels"]}
    assert states == {lore: ("ok", 1), raid: ("ok", 1), plain: ("no_address", None)}
    assert (unread(conn, lore), unread(conn, raid)) == (1, 1)  # the menu says the same


def test_reading_the_inbox_is_read_only_and_never_fetches_a_body(tmp_path, fake_imap):
    conn, *_ = setup_channels(tmp_path)
    fake_imap.inbox = [message(To="lore.media@example.com", Subject="Hello")]
    read(conn)
    (client,) = fake_imap.instances
    assert ("select", "INBOX", True) in client.commands
    assert {c[1] for c in client.commands if c[0] == "uid"} == {"SEARCH", "FETCH"}
    for command in client.commands:
        if command[:2] == ("uid", "FETCH"):
            assert command[3].startswith("(BODY.PEEK[HEADER.FIELDS (")
            assert "BODY[" not in command[3] and "RFC822" not in command[3]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("=?utf-8?B?SMOpbGxv?= =?iso-8859-1?Q?_=E9t=E9?=", "Héllo été"),
        ("=?no-such-charset?Q?plain?=", "plain"),
        ("=?utf-8?B?abcde?=", "=?utf-8?B?abcde?="),  # broken: shown as written
        ("Crème ☕ brûlée", "Crème ☕ brûlée"),  # raw UTF-8, not encoded
        ("=?utf-8?Q?two=0D=0Alines=E2=80=AE!?=", "two lines !"),
        ("<img src=x onerror=alert(1)>", "<img src=x onerror=alert(1)>"),  # only ever text
    ],
)
def test_odd_subjects_are_decoded_safely(header, expected):
    assert emails.summary(f"Subject: {header}\r\n\r\n".encode())["subject"] == expected


def test_odd_bytes_missing_and_unreadable_headers_do_not_fail():
    assert emails.summary(b"Subject: \xff\xfe ok\r\n\r\n")["subject"].endswith("ok")
    assert emails.summary(b"\r\n") == {"sender": "", "subject": "", "date": None}
    assert emails.summary(b"Date: soon\r\n\r\n")["date"] is None
    encoded = b"From: =?utf-8?Q?Zo=C3=A9?= <zoe@example.org>\r\n\r\n"
    assert emails.summary(encoded)["sender"] == "Zoé"
    assert len(emails.summary(b"Subject: " + b"a" * 2000)["subject"]) == emails.TEXT_LIMIT


def test_only_the_newest_are_listed_and_the_count_stays_exact(tmp_path, fake_imap, monkeypatch):
    monkeypatch.setattr(emails, "LIST_LIMIT", 2)
    conn, lore, *_ = setup_channels(tmp_path)
    fake_imap.inbox = [message(To="lore.media@example.com", Subject=f"n{n}") for n in range(1, 6)]
    found = read(conn)
    assert [m["subject"] for m in found["emails"]] == ["n5", "n4"]
    assert next(c for c in found["channels"] if c["id"] == lore)["unread"] == 5
    details = fake_imap.instances[0].commands[-2]
    assert details[2] == b"4,5"  # summaries are asked for the listed messages only


def test_a_channel_with_the_feature_off_is_not_read(tmp_path, fake_imap):
    conn, lore, raid, _ = setup_channels(tmp_path)
    with conn.transaction():
        features.set_enabled(conn, lore, {emails.FEATURE: False})
    fake_imap.inbox = [message(To="lore.media@example.com"), message(To="raid.media@example.com")]
    found = read(conn)
    assert [m["channel_id"] for m in found["emails"]] == [raid]
    assert next(c for c in found["channels"] if c["id"] == lore)["state"] == "off"


def test_no_mailbox_and_no_address_never_sign_in(tmp_path, fake_imap):
    conn, *_ = setup_channels(tmp_path)
    assert read(conn, Settings())["state"] == "not_set_up"
    with conn.transaction():
        conn.execute("UPDATE channels SET email_alias = NULL")
    assert read(conn)["state"] == "ok"
    assert fake_imap.instances == []


def test_a_mailbox_error_is_said_without_a_secret_and_logs_nothing(tmp_path, fake_imap, caplog):
    conn, lore, *_ = setup_channels(tmp_path)
    fake_imap.fail_login = True
    with caplog.at_level(logging.DEBUG):
        found = read(conn)
    assert found["state"] == "error" and found["emails"] == []
    assert FAKE_PASSWORD not in found["error"]
    assert "@" not in caplog.text
    assert unread(conn, lore) is None


def test_one_read_answers_for_a_moment(tmp_path, fake_imap):
    conn, *_ = setup_channels(tmp_path)
    reader = emails.Reader()
    emails.inbox(conn, SETTINGS, reader)
    emails.inbox(conn, SETTINGS, reader)
    assert len(fake_imap.instances) == 1


def test_the_api_reads_the_mailbox_and_counts_what_waits(tmp_path, fake_imap):
    setup_channels(tmp_path)
    fake_imap.inbox = [message(To="lore.media@example.com", Subject="Hi")]
    settings = Settings(
        database_url=database.URL,
        data_dir=tmp_path,
        imap_host="h",
        imap_user="me",
        imap_password=FAKE_PASSWORD,
    )
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.get("/api/inbox-counts").json() == {"comments": None, "emails": None}
        assert client.get("/api/emails").json()["emails"][0]["subject"] == "Hi"
        assert client.get("/api/inbox-counts").json() == {"comments": None, "emails": 1}
        refused = client.get("/api/emails", headers={"Sec-Fetch-Site": "cross-site"})
        assert refused.status_code == 403
        assert client.get("/api/emails", headers={"Host": "evil.example"}).status_code == 403


def test_comments_waiting_is_unknown_until_read(tmp_path):
    conn, lore, raid, plain = setup_channels(tmp_path)
    assert comments.waiting(conn) is None
    with conn.transaction():
        conn.execute(
            "UPDATE accounts SET comments_synced_at = '2026-12-01T00:00:00Z' WHERE channel_id = %s",
            (lore,),
        )
    assert comments.waiting(conn) == 0
    with conn.transaction():
        features.set_enabled(conn, lore, {comments.FEATURE: False})
    assert comments.waiting(conn) is None
