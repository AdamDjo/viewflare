"""The PostgreSQL database of this test run.

The server is the development one (`npm run db`) unless VIEWFLARE_TEST_SERVER names another.
The database is this process's own, so parallel workers and runs never meet. Its name always
starts with `viewflare_test_`: tests never touch the development data.
"""

import os

from psycopg.conninfo import make_conninfo

from viewflare.core import db

SERVER = os.environ.get("VIEWFLARE_TEST_SERVER", "").rstrip("/") or (
    "postgresql://viewflare:viewflare@127.0.0.1:54329"
)
PREFIX = "viewflare_test_"
NAME = f"{PREFIX}{os.getpid()}"
URL = f"{SERVER}/{NAME}"
# Only used to create and drop the databases of the run.
ADMIN_URL = f"{SERVER}/postgres"
# The login the app and most tests use, bound by row level security, unlike the one above.
APP_PASSWORD = "viewflare-test"
APP_ROLE = f"{NAME}_app"
APP_URL = make_conninfo(URL, user=APP_ROLE, password=APP_PASSWORD)
# The owner of the install, inserted before every test: the user most of them act as.
OWNER = 1


def connect(user: int = OWNER) -> db.Connection:
    """The app's own login, working for this user, to close by hand."""
    conn = db.connect(APP_URL)
    db.act_for(conn, user)
    return conn


def let_time_pass(interval: str = "1 day") -> None:
    """Move back when everything was last read from YouTube, as if `interval` had gone by
    since: a later refresh then reads it again."""
    with db.open_db(URL, db.SYSTEM) as conn:
        for table, columns in (
            ("accounts", ("videos_synced_at", "videos_listed_at")),
            ("videos", ("synced_at", "comments_read_at")),
        ):
            moved = ", ".join(f"{column} = {column} - %(interval)s::interval" for column in columns)
            conn.execute(f"UPDATE {table} SET {moved}", {"interval": interval})
