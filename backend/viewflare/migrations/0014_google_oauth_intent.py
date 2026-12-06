"""a Google sign-in can also add a channel (see studio.py): its state then belongs to
no account yet. `intent` says which: 'account' (connect that account) or 'new' (add the
channel Google's user picks). Pending states are minutes old: dropping them is harmless.
"""

SQL = """
DROP TABLE google_oauth_states;
CREATE TABLE google_oauth_states (
    state         TEXT PRIMARY KEY,
    account_id    INTEGER REFERENCES accounts (id) ON DELETE CASCADE,
    intent        TEXT NOT NULL DEFAULT 'account' CHECK (intent IN ('account', 'new')),
    code_verifier TEXT NOT NULL,
    created_at    INTEGER NOT NULL,
    CHECK (intent = 'new' OR account_id IS NOT NULL)
);
"""
