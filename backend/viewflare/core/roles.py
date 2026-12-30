"""The database role the app runs as, and the proof that it cannot get around the rules.

Migrations run as the owner of the schema, the login of VIEWFLARE_DATABASE_URL. The app then
connects as a second login, `<database>_app`, which owns nothing and is bound by row level
security. ViewFlare creates it at start and derives its password from the secret key, so
there is no password to set, and none by default.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

SUFFIX = "_app"
MAX_NAME = 63


def role_name(database: str) -> str:
    return database[: MAX_NAME - len(SUFFIX)] + SUFFIX


def password_for(secret_key: str) -> str:
    return hmac.new(secret_key.encode(), b"viewflare.database.app", hashlib.sha256).hexdigest()


def app_url(database_url: str, password: str) -> str:
    """The same database, reached with the app's own login."""
    given = conninfo_to_dict(database_url)
    # What libpq takes when the address names no database.
    database = (
        given.get("dbname")
        or os.environ.get("PGDATABASE")
        or given.get("user")
        or os.environ.get("PGUSER")
        or getpass.getuser()
    )
    return make_conninfo(database_url, user=role_name(str(database)), password=password)


def ensure_app_role(conn: psycopg.Connection, password: str) -> None:
    """Create the app's login, or give it its password again, and only the rights it needs.

    Run as the owner of the schema, after the migrations.
    """
    database = conn.execute("SELECT current_database()").fetchone()[0]
    name = role_name(database)
    role = sql.Identifier(name)
    # Hashed here: the password never travels, and never reaches the server's logs.
    hashed = conn.pgconn.encrypt_password(password.encode(), name.encode()).decode()
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    verb = sql.SQL("ALTER" if exists else "CREATE")
    try:
        conn.execute(
            sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(verb, role, sql.Literal(hashed))
        )
    except psycopg.errors.InsufficientPrivilege:
        raise RuntimeError(
            f"ViewFlare cannot create the database login '{name}' it runs as. Give the user "
            "of VIEWFLARE_DATABASE_URL the right to: ALTER ROLE <user> CREATEROLE;"
        ) from None
    for statement in (
        "GRANT CONNECT ON DATABASE {database} TO {role}",
        "GRANT USAGE ON SCHEMA public TO {role}",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
        "REVOKE ALL ON schema_migrations FROM {role}",
    ):
        conn.execute(sql.SQL(statement).format(database=sql.Identifier(database), role=role))


def require_confined(conn: psycopg.Connection) -> None:
    """Refuse to run as a role that row level security would not hold.

    Called on the app's own connection: a role can also use what the roles it belongs to have.
    """
    unsafe = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_roles r WHERE (r.rolsuper OR r.rolbypassrls "
        "OR r.rolcreaterole) AND pg_has_role(current_user, r.oid, 'MEMBER')) "
        "OR EXISTS (SELECT 1 FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace "
        "AND c.relkind IN ('r', 'p') AND pg_has_role(current_user, c.relowner, 'MEMBER'))"
    ).fetchone()[0]
    if unsafe:
        raise RuntimeError(
            "ViewFlare will not run: its database role could read everybody's data (it is a "
            "superuser, bypasses row level security, creates roles or owns the tables)."
        )
