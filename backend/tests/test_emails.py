"""Unread emails per channel alias: counted through a fake IMAP server, read-only."""

import imaplib

import database
import pytest
from test_videos import add_channel

from viewflare.analytics import overview
from viewflare.core import features
from viewflare.core.config import Settings
from viewflare.core.db import connect, init_db
from viewflare.inbox import emails
from viewflare.jobs import scheduler

# Built at runtime so secret scanners do not mistake a test value for a real password.
FAKE_PASSWORD = "x" * 12
SETTINGS = Settings(imap_host="imap.example.com", imap_user="me", imap_password=FAKE_PASSWORD)


def message(**headers) -> bytes:
    return "".join(f"{name}: {value}\r\n" for name, value in headers.items()).encode() + b"\r\n"


class FakeImap:
    """Records every command. Unread messages are those listed in `inbox`."""

    inbox: list[bytes] = []
    instances: list["FakeImap"] = []
    fail_login = False

    def __init__(self, host, port, **kwargs):
        self.commands: list[tuple] = []
        self.kwargs = kwargs
        self.address = (host, port)
        FakeImap.instances.append(self)

    def login(self, user, password):
        self.commands.append(("login",))
        if FakeImap.fail_login:
            raise imaplib.IMAP4.error(f"LOGIN failed for {user} {password}")
        return "OK", [b"ok"]

    def select(self, mailbox="INBOX", readonly=False):
        self.commands.append(("select", mailbox, readonly))
        return "OK", [b"1"]

    def uid(self, command, *args):
        self.commands.append(("uid", command, *args))
        if command == "SEARCH":
            return "OK", [b" ".join(str(n + 1).encode() for n in range(len(self.inbox)))]
        parts = []
        for number in args[0].split(b","):
            parts.append(
                (b"%s (UID %s BODY[HEADER] {1}" % (number, number), self.inbox[int(number) - 1])
            )
            parts.append(b")")
        return "OK", parts

    def logout(self):
        self.commands.append(("logout",))


@pytest.fixture(autouse=True)
def fake_imap():
    FakeImap.inbox = []
    FakeImap.instances = []
    FakeImap.fail_login = False
    return FakeImap


def setup_channels(tmp_path):
    init_db(database.URL)
    lore = add_channel(tmp_path, "Lore", "UC1")
    raid = add_channel(tmp_path, "Raid", "UC2")
    plain = add_channel(tmp_path, "Plain", "UC3")
    conn = connect(database.URL)
    with conn.transaction():
        conn.execute(
            "UPDATE channels SET email_alias = 'Lore.Media@example.com' WHERE id = %s", (lore,)
        )
        conn.execute(
            "UPDATE channels SET email_alias = 'raid.media@example.com' WHERE id = %s", (raid,)
        )
    return conn, lore, raid, plain


def unread(conn, channel_id):
    return conn.execute(
        "SELECT emails_unread FROM channels WHERE id = %s", (channel_id,)
    ).fetchone()[0]


def test_counts_unread_per_alias_from_every_recipient_header(tmp_path, fake_imap):
    conn, lore, raid, plain = setup_channels(tmp_path)
    fake_imap.inbox = [
        message(To="Fan <lore.media@example.com>"),
        message(To="list@example.org", **{"Delivered-To": "LORE.media@example.com"}),
        message(
            To="a@x.org, raid.media@example.com", **{"X-Original-To": "raid.media@example.com"}
        ),
        message(To="someone@else.org"),
        message(To="notlore.media@example.com"),  # same tail, other address
    ]
    assert emails.sync_all(conn, SETTINGS, fake_imap) is True
    assert unread(conn, lore) == 2
    assert unread(conn, raid) == 1
    assert unread(conn, plain) is None  # no alias: nothing to count


def test_the_mailbox_is_opened_read_only_and_nothing_is_changed(tmp_path, fake_imap):
    conn, *_ = setup_channels(tmp_path)
    fake_imap.inbox = [message(To="lore.media@example.com")]
    emails.sync_all(conn, SETTINGS, fake_imap)
    (client,) = fake_imap.instances
    assert ("select", "INBOX", True) in client.commands  # EXAMINE, never a writable SELECT
    verbs = {c[1] for c in client.commands if c[0] == "uid"}
    assert verbs == {"SEARCH", "FETCH"}  # no STORE, COPY or EXPUNGE
    fetch = next(c for c in client.commands if c[:2] == ("uid", "FETCH"))
    assert "BODY.PEEK" in fetch[3]  # a plain BODY[] fetch would mark the email as read
    assert client.commands[-1] == ("logout",)
    assert client.address == ("imap.example.com", 993)
    assert client.kwargs["ssl_context"] is not None


def test_no_mailbox_configured_is_silent(tmp_path, fake_imap):
    conn, lore, *_ = setup_channels(tmp_path)
    emails.run_once(conn, Settings())
    assert fake_imap.instances == []
    assert emails.last_run(conn) is None
    assert unread(conn, lore) is None


def test_a_failed_sign_in_is_recorded_without_the_password(tmp_path, fake_imap):
    conn, lore, *_ = setup_channels(tmp_path)
    fake_imap.fail_login = True
    emails.run_once(conn, Settings(imap_host="h", imap_user="me", imap_password=FAKE_PASSWORD))
    run = emails.last_run(conn)
    assert run["ok"] == 0
    assert FAKE_PASSWORD not in run["message"]
    assert unread(conn, lore) is None


def test_a_channel_with_the_feature_off_is_left_out(tmp_path, fake_imap):
    conn, lore, raid, _ = setup_channels(tmp_path)
    with conn.transaction():
        features.set_enabled(conn, lore, {emails.FEATURE: False})
    fake_imap.inbox = [message(To="lore.media@example.com"), message(To="raid.media@example.com")]
    emails.sync_all(conn, SETTINGS, fake_imap)
    assert unread(conn, lore) is None
    assert unread(conn, raid) == 1
    cards = {
        c["id"]: c
        for c in overview.build(
            conn, {"enabled": True, "next_run_at": None, "off_reason": None, "last_run": None}, 0
        )["channels"]
    }
    assert cards[lore]["unread_emails"] is None
    assert cards[raid]["unread_emails"] == 1


def test_a_removed_alias_clears_the_count(tmp_path, fake_imap):
    conn, lore, *_ = setup_channels(tmp_path)
    fake_imap.inbox = [message(To="lore.media@example.com")]
    emails.sync_all(conn, SETTINGS, fake_imap)
    with conn.transaction():
        conn.execute("UPDATE channels SET email_alias = NULL WHERE id = %s", (lore,))
    emails.sync_all(conn, SETTINGS, fake_imap)
    assert unread(conn, lore) is None


def test_the_job_is_recorded_and_runs_every_fifteen_minutes(tmp_path, fake_imap, monkeypatch):
    conn, lore, *_ = setup_channels(tmp_path)
    monkeypatch.setattr(emails.imaplib, "IMAP4_SSL", fake_imap)
    fake_imap.inbox = [message(To="lore.media@example.com")]
    assert emails.is_due(conn)
    emails.run_once(conn, SETTINGS)
    run = emails.last_run(conn)
    assert run["ok"] == 1 and run["finished_at"]
    assert unread(conn, lore) == 1
    assert not emails.is_due(conn)
    # The videos job keeps its own record.
    assert scheduler.last_run(conn) is None


def test_a_non_ascii_password_is_refused_without_quoting_it(tmp_path):
    conn, *_ = setup_channels(tmp_path)
    settings = Settings(imap_host="h", imap_user="me", imap_password="pässword")

    class AsciiImap(FakeImap):
        def login(self, user, password):
            password.encode("ascii")  # what imaplib does

    with pytest.raises(emails.EmailError) as caught:
        emails.sync_all(conn, settings, AsciiImap)
    assert "ä" not in str(caught.value) and caught.value.__cause__ is None
