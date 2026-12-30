"""Money: what the channel's views earn or would earn.

Revenue is real (the YouTube Analytics API, with the optional revenue access of a channel) or
an estimate, views / 1000 × RPM, given as a low-high range. The RPM comes from, best first:
the channel's own real revenue, the real RPM of another of the user's channels (same format),
or a range the user typed. There is no default and no market average.

Currencies are never added together. Revenue figures stay in the database: they are never
logged, put in an error message or sent anywhere.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime, timedelta

from viewflare.analytics import channel_analytics, partner, studio, verdict
from viewflare.core import features, switch
from viewflare.core.config import Settings
from viewflare.core.db import Connection, Row, lock, transaction
from viewflare.core.vault import VaultError
from viewflare.platforms import google

FEATURE = "money"
# Asked again in full each time, in one call: Google revises revenue until the middle of
# the next month. It also covers the longest period of the app.
REVENUE_DAYS = 90
CURRENCY = "USD"  # the currency asked of Google
CURRENCIES = ("USD", "EUR", "GBP", "CAD", "AUD", "CHF")
MAX_RPM = 1_000
# An RPM is revenue per thousand views: below that, a figure says nothing.
MIN_RPM_VIEWS = 1_000
LENDER_WEEKS = 12
FORMATS = ("video", "short")

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _marks(values: list) -> str:
    return ", ".join(["%s"] * len(values))


# --- Fetching ----------------------------------------------------------------------------


def fetch_revenue(token: str, start: str, end: str) -> list[tuple[str, str, float]]:
    """(day, format, revenue) in CURRENCY. The format is 'all' when Google refuses the split
    between Shorts and videos for this channel."""
    query = {
        "startDate": start,
        "endDate": end,
        "metrics": "estimatedRevenue",
        "currency": CURRENCY,
        "sort": "day",
    }
    try:
        split = True
        rows = channel_analytics._report(token, {**query, "dimensions": "day,creatorContentType"})
    except google.GoogleError as exc:
        if exc.status != 400:
            raise
        split = False
        rows = channel_analytics._report(token, {**query, "dimensions": "day"})
    found = []
    for row in rows:
        try:
            day, *code, value = row
            kind = channel_analytics._format(code[0]) if split else "all"
            if value is None or not math.isfinite(float(value)):
                continue
            found.append((str(day), kind, float(value)))
        except (TypeError, ValueError, IndexError):
            continue  # one odd row must not hide the others
    return found


def fetch_watch(token: str, start: str, shorts_start: str, end: str) -> tuple[float, int]:
    """Watch minutes of videos since `start`, and engaged Shorts views since `shorts_start`."""
    rows = channel_analytics._report(
        token,
        {
            "startDate": start,
            "endDate": end,
            "dimensions": "day,creatorContentType",
            "metrics": "estimatedMinutesWatched,engagedViews",
            "sort": "day",
        },
    )
    minutes, shorts = 0.0, 0
    for row in rows:
        try:
            day, code, watched, engaged = row
            kind = channel_analytics._format(code)
            if kind == "video":
                minutes += float(watched or 0)
            elif kind == "short" and str(day) >= shorts_start:
                shorts += int(engaged or 0)
        except (TypeError, ValueError):
            continue
    return minutes, shorts


def _not_a_partner(exc: google.GoogleError) -> bool:
    """Google answers a bare "Forbidden" outside the Partner Program. A 403 for the quota or
    a disabled API says nothing about the channel."""
    return exc.status == 403 and "forbidden" in str(exc).lower()


def sync_account(conn: Connection, settings: Settings, account_id: int) -> str | None:
    """Fetch the Partner Program figures and, where allowed, the revenue of one connected
    account. Returns what failed, without any figure."""
    vault = studio._require_configured(settings)
    row = conn.execute(
        "SELECT * FROM google_connections WHERE account_id = %s", (account_id,)
    ).fetchone()
    if row is None:
        return None
    wanted = conn.execute(
        "SELECT 1 FROM revenue_access WHERE account_id = %s", (account_id,)
    ).fetchone()
    with transaction(conn):
        if not studio.still_connected(conn, account_id):
            return None
        conn.execute(
            "INSERT INTO money_syncs (account_id, tried_at) VALUES (%s, %s) "
            "ON CONFLICT (account_id) DO UPDATE SET tried_at = excluded.tried_at",
            (account_id, _iso(_now())),
        )
    token = studio._access_token(conn, settings, vault, row)
    end = _now().date() - timedelta(days=1)
    failed = None

    try:
        minutes, shorts = fetch_watch(
            token,
            (end - timedelta(days=partner.HOURS_DAYS - 1)).isoformat(),
            (end - timedelta(days=partner.SHORTS_DAYS - 1)).isoformat(),
            end.isoformat(),
        )
    except google.GoogleError as exc:
        failed = "Google did not send watch hours."
        log.warning("Watch hours failed (%s)", exc.status)
        with transaction(conn):
            conn.execute(
                "UPDATE money_syncs SET watch_error = %s WHERE account_id = %s",
                (failed, account_id),
            )
    else:
        with transaction(conn):
            conn.execute(
                "UPDATE money_syncs SET watch_minutes = %s, short_views = %s, watch_error = NULL "
                "WHERE account_id = %s",
                (minutes, shorts, account_id),
            )

    if not wanted or not google.has_revenue_scope(row["scope"]):
        return failed
    refused = False
    try:
        start = (end - timedelta(days=REVENUE_DAYS - 1)).isoformat()
        found = fetch_revenue(token, start, end.isoformat())
    except google.GoogleError as exc:
        refused = _not_a_partner(exc)
        if refused:  # a state of the channel, not a failed refresh
            error = "Google refused revenue: is the channel in the Partner Program?"
        else:
            error = failed = "Google did not send revenue."
    else:
        # No row is no answer, never zero: what was stored stays.
        error = None if found else "Google has sent no revenue yet."
        with transaction(conn):
            if not studio.still_connected(conn, account_id):
                return failed
            lock(conn, f"revenue_days:{account_id}")
            conn.executemany(
                "DELETE FROM revenue_days WHERE account_id = %s AND day = %s",
                [(account_id, day) for day in {day for day, _, _ in found}],
            )
            conn.executemany(
                "INSERT INTO revenue_days "
                "(account_id, day, format, revenue, currency) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (account_id, day, format) DO UPDATE SET "
                "revenue = excluded.revenue, currency = excluded.currency",
                [(account_id, *entry, CURRENCY) for entry in found],
            )
    with transaction(conn):
        conn.execute(
            "UPDATE money_syncs SET revenue_error = %s, refused = %s WHERE account_id = %s",
            (error, refused, account_id),
        )
    return failed


def sync_all(
    conn: Connection,
    settings: Settings,
    *,
    force: bool = False,
    account_id: int | None = None,
) -> list[str]:
    """Sync every connected, active account whose channel keeps "Money" and "Studio metrics"
    on. Without `force`, an account tried less than SYNC_EVERY ago is left alone."""
    if not switch.network_on(conn, "youtube"):
        return []
    if not settings.google_configured:
        return []
    off = features.disabled_channels(conn, FEATURE) | features.disabled_channels(
        conn, "studio_metrics"
    )
    errors: list[str] = []
    due_before = _iso(_now() - studio.SYNC_EVERY)
    for row in conn.execute(
        "SELECT accounts.id, accounts.channel_id, g.needs_reconnect, s.tried_at "
        "FROM google_connections g JOIN accounts ON accounts.id = g.account_id "
        "JOIN channels ON channels.id = accounts.channel_id "
        "LEFT JOIN money_syncs s ON s.account_id = g.account_id "
        "WHERE accounts.user_id = viewflare_user_id() AND accounts.archived_at IS NULL "
        "AND channels.archived_at IS NULL "
        "ORDER BY accounts.id"
    ).fetchall():
        if row["channel_id"] in off or row["needs_reconnect"]:
            continue
        if account_id is not None and row["id"] != account_id:
            continue
        if not force and row["tried_at"] and row["tried_at"] > due_before:
            continue
        try:
            error = sync_account(conn, settings, row["id"])
        except (google.GoogleError, VaultError, studio.StudioError) as exc:
            error = str(exc)
        except Exception as exc:  # one account must never stop the others
            log.error("Money sync failed (%s)", type(exc).__name__)
            error = f"Unexpected error ({type(exc).__name__}). See the ViewFlare logs."
        if error:
            errors.append(error)
    return errors


# --- The RPM the user types --------------------------------------------------------------


class RpmError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def _amount(field: str, text: str) -> float:
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        raise RpmError(field, "Enter a number.") from None
    if not math.isfinite(value) or value <= 0:
        raise RpmError(field, "Must be above 0.")
    if value > MAX_RPM:
        raise RpmError(field, f"At most {MAX_RPM}.")
    return value


def set_rpm(
    conn: Connection, channel_id: int, currency: str, ranges: dict[str, tuple[str, str]]
) -> None:
    """Replace the typed ranges of a channel; a format with both ends empty has none."""
    if currency not in CURRENCIES:
        raise RpmError("currency", "Unknown currency.")
    rows = []
    for kind in FORMATS:
        low, high = ranges.get(kind, ("", ""))
        if not low.strip() and not high.strip():
            continue
        low_value = _amount(f"{kind}_low", low)
        high_value = _amount(f"{kind}_high", high)
        if low_value > high_value:
            raise RpmError(f"{kind}_high", "Below the low value.")
        rows.append((channel_id, kind, low_value, high_value, currency))
    with transaction(conn):
        lock(conn, f"channel_rpm:{channel_id}")
        conn.execute("DELETE FROM channel_rpm WHERE channel_id = %s", (channel_id,))
        conn.executemany(
            "INSERT INTO channel_rpm (channel_id, format, low, high, currency) "
            "VALUES (%s, %s, %s, %s, %s)",
            rows,
        )


def typed_rpm(conn: Connection, channel_id: int) -> dict:
    rows = conn.execute(
        "SELECT format, low, high, currency FROM channel_rpm WHERE channel_id = %s", (channel_id,)
    ).fetchall()
    return {
        "currency": rows[0]["currency"] if rows else CURRENCY,
        **{kind: None for kind in FORMATS},
        **{row["format"]: {"low": row["low"], "high": row["high"]} for row in rows},
    }


# --- Figures -----------------------------------------------------------------------------


def _accounts(conn: Connection, channel_id: int) -> list[int]:
    return [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM accounts WHERE user_id = viewflare_user_id() AND channel_id = %s "
            "AND platform = 'youtube' "
            "AND platform_id IS NOT NULL AND archived_at IS NULL ORDER BY id",
            (channel_id,),
        )
    ]


def _views(conn: Connection, accounts: list[int], start: str, end: str) -> dict[str, int]:
    return {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT format, SUM(views) FROM channel_analytics_days "
            f"WHERE account_id IN ({_marks(accounts)}) AND day BETWEEN %s AND %s GROUP BY format",
            [*accounts, start, end],
        )
        if row[1] is not None
    }


def _revenue_span(conn: Connection, accounts: list[int]) -> tuple[str, str] | None:
    """The first and last day every one of these accounts has revenue for."""
    rows = conn.execute(
        "SELECT MIN(day), MAX(day) FROM revenue_days "
        f"WHERE account_id IN ({_marks(accounts)}) GROUP BY account_id",
        accounts,
    ).fetchall()
    if not accounts or len(rows) != len(accounts):
        return None
    return max(row[0] for row in rows), min(row[1] for row in rows)


def _revenue(conn: Connection, accounts: list[int], start: str, end: str) -> dict:
    return {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT format, SUM(revenue) FROM revenue_days "
            f"WHERE account_id IN ({_marks(accounts)}) AND day BETWEEN %s AND %s GROUP BY format",
            [*accounts, start, end],
        )
    }


def _lenders(conn: Connection) -> list[dict]:
    """Channels whose real revenue can give an RPM to others: per format, the lowest and
    highest weekly RPM of weeks with enough views, from at least `verdict.MIN_WEEKS` of them.
    A channel that is off is left out of comparisons between channels."""
    off = switch.off_channels(conn) | features.disabled_channels(conn, FEATURE)
    lenders = []
    for channel in conn.execute(
        "SELECT id, name FROM channels WHERE user_id = viewflare_user_id() "
        "AND archived_at IS NULL ORDER BY id"
    ).fetchall():
        accounts = _accounts(conn, channel["id"])
        span = None if channel["id"] in off else _revenue_span(conn, accounts)
        if span is None:
            continue
        first, last = span
        ranges = {}
        for kind in FORMATS:
            rpms, total_views = [], 0
            for week in range(LENDER_WEEKS):
                end = date.fromisoformat(last) - timedelta(days=7 * week)
                start = end - timedelta(days=6)
                if start.isoformat() < first:
                    break
                between = (start.isoformat(), end.isoformat())
                views = _views(conn, accounts, *between).get(kind, 0)
                earned = _revenue(conn, accounts, *between).get(kind, 0.0)
                # A week that paid nothing (not yet monetized) says nothing about an RPM.
                if views < MIN_RPM_VIEWS or earned <= 0:
                    continue
                rpms.append(earned / views * 1000)
                total_views += views
            if len(rpms) >= verdict.MIN_WEEKS:
                ranges[kind] = (min(rpms), max(rpms), total_views)
        if ranges:
            lenders.append({"id": channel["id"], "name": channel["name"], "ranges": ranges})
    return lenders


def _line(kind: str, views: int, **values) -> dict:
    return {
        "format": kind,
        "views": views,
        "revenue": None,
        "low": None,
        "high": None,
        "rpm_low": None,
        "rpm_high": None,
        "currency": None,
        "source": None,
        "source_name": None,
    } | values


def _real_lines(conn: Connection, accounts: list[int], since: str, until: str) -> list[dict]:
    earned = _revenue(conn, accounts, since, until)
    views = _views(conn, accounts, since, until)

    def line(kind: str, seen: int, money: float) -> dict:
        rpm = money / seen * 1000 if seen >= MIN_RPM_VIEWS else None
        return _line(
            kind,
            seen,
            revenue=money,
            rpm_low=rpm,
            rpm_high=rpm,
            currency=CURRENCY,
            source="google",
        )

    if "all" in earned:  # no split from Google: one line, never an invented share
        return [line("all", sum(views.values()), sum(earned.values()))]
    kinds = list(FORMATS)
    kinds += sorted(kind for kind, value in earned.items() if kind not in kinds and value)
    return [line(kind, views.get(kind, 0), earned.get(kind, 0.0)) for kind in kinds]


def _estimated_lines(
    views: dict[str, int], channel_id: int, lenders: list[dict], typed: dict
) -> list[dict]:
    lines = []
    for kind in FORMATS:
        seen = views.get(kind, 0)
        others = [
            lender for lender in lenders if lender["id"] != channel_id and kind in lender["ranges"]
        ]
        if others:  # the one with the most views says the most
            best = max(others, key=lambda lender: lender["ranges"][kind][2])
            low, high, _ = best["ranges"][kind]
            source = {"source": "channel", "source_name": best["name"], "currency": CURRENCY}
        elif typed[kind]:
            low, high = typed[kind]["low"], typed[kind]["high"]
            source = {"source": "typed", "currency": typed["currency"]}
        else:
            lines.append(_line(kind, seen))
            continue
        lines.append(
            _line(
                kind,
                seen,
                rpm_low=low,
                rpm_high=high,
                low=seen / 1000 * low,
                high=seen / 1000 * high,
                **source,
            )
        )
    return lines


def _total(lines: list[dict]) -> dict | None:
    """Both formats together, only when every line with views has a figure in one currency."""
    real = [line for line in lines if line["revenue"] is not None]
    if real:
        return {
            "kind": "real",
            "revenue": sum(line["revenue"] for line in real),
            "currency": real[0]["currency"],
        }
    seen = [line for line in lines if line["views"]]
    if not seen or any(line["low"] is None for line in seen):
        return None
    if len({line["currency"] for line in seen}) != 1:
        return None
    return {
        "kind": "estimate",
        "low": sum(line["low"] for line in seen),
        "high": sum(line["high"] for line in seen),
        "currency": seen[0]["currency"],
    }


def _access(conn: Connection, accounts: list[int]) -> tuple[str, str | None, bool]:
    """Whether real revenue is turned on ('none' to connect first, 'off', 'on' or 'lost'),
    what Google said at the last try, and whether it refused."""
    if not accounts:
        return "none", None, False
    row = conn.execute(
        "SELECT g.scope, g.needs_reconnect, r.account_id AS wanted, s.revenue_error, s.refused "
        "FROM google_connections g "
        "LEFT JOIN revenue_access r ON r.account_id = g.account_id "
        "LEFT JOIN money_syncs s ON s.account_id = g.account_id WHERE g.account_id = %s",
        (accounts[0],),
    ).fetchone()
    if row is None:
        return "none", None, False
    if row["wanted"] is None:
        return "off", None, False
    if row["needs_reconnect"] or not google.has_revenue_scope(row["scope"]):
        return "lost", None, False
    return "on", row["revenue_error"], bool(row["refused"])


def _card(
    conn: Connection,
    channel: Row,
    days: int,
    lenders: list[dict],
    off: bool,
    today: date,
) -> dict:
    accounts = _accounts(conn, channel["id"])
    enabled = features.enabled_for(conn, channel["id"])
    card = {
        "id": channel["id"],
        "name": channel["name"],
        "avatar_url": channel["avatar_url"],
        "off": off,
        "state": "ok",
        "through": None,
        "since": None,
        "access": "none",
        "error": None,
        "monetized": None,
        "lines": [],
        "total": None,
        "partner": None,
    }
    if not enabled[FEATURE]:
        return card | {"state": "feature_off"}
    if not accounts:
        return card | {"state": "no_youtube"}
    card["access"], card["error"], refused = _access(conn, accounts)
    watch = conn.execute(
        f"SELECT watch_error FROM money_syncs WHERE account_id IN ({_marks(accounts)}) "
        "AND watch_error IS NOT NULL",
        accounts,
    ).fetchone()
    card["error"] = card["error"] or (watch and watch[0])
    window = channel_analytics.window(conn, accounts, days)
    through = window[3] if window else None
    card["partner"] = partner.progress(conn, accounts, today, through, forecast=not off)
    if window is None:
        connected = conn.execute(
            f"SELECT 1 FROM google_connections WHERE account_id IN ({_marks(accounts)})", accounts
        ).fetchone()
        if not enabled["studio_metrics"]:
            return card | {"state": "studio_off"}
        return card | {"state": "waiting" if connected else "connect"}
    first, _, start, end = window
    since, until = max(start, first).isoformat(), end.isoformat()
    span = _revenue_span(conn, accounts)
    if span and span[1] >= since and span[0] <= until:
        since, until = max(since, span[0]), min(until, span[1])
        card["lines"] = _real_lines(conn, accounts, since, until)
        # Real money earned at all means a partner, unless Google now refuses the channel.
        if not refused and any(line["revenue"] for line in card["lines"]):
            card["monetized"] = True
    else:
        views = _views(conn, accounts, since, until)
        typed = typed_rpm(conn, channel["id"])
        card["lines"] = _estimated_lines(views, channel["id"], lenders, typed)
        if not refused and _revenue_earned(conn, accounts):
            card["monetized"] = True
    card["since"] = since if since > start.isoformat() else None
    card["through"] = until
    card["total"] = _total(card["lines"])
    return card


def _revenue_earned(conn: Connection, accounts: list[int]) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM revenue_days "
            f"WHERE account_id IN ({_marks(accounts)}) AND revenue > 0 LIMIT 1",
            accounts,
        ).fetchone()
        is not None
    )


def build(
    conn: Connection, days: int, channel_id: int | None = None, today: date | None = None
) -> list[dict]:
    """The money figures of one channel, or of every one that is on and keeps "Money", in the
    order they were made. No figure is ever added across channels."""
    today = today or _now().date()
    off = switch.off_channels(conn)
    lenders = _lenders(conn)
    channels = conn.execute(
        "SELECT id, name, avatar_url FROM channels WHERE user_id = viewflare_user_id() "
        "AND archived_at IS NULL "
        "AND (%s::bigint IS NULL OR id = %s) ORDER BY id",
        (channel_id, channel_id),
    ).fetchall()
    cards = [_card(conn, c, days, lenders, c["id"] in off, today) for c in channels]
    if channel_id is not None:
        return cards
    return [c for c in cards if not c["off"] and c["state"] != "feature_off"]
