"""connection settings entered in the app (see connections.py). Secret values are
stored encrypted with the secret key; `secret` says which ones.
"""

SQL = """
CREATE TABLE app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    secret     INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""
