"""features switched on or off per channel (see features.py). Only choices are stored;
a feature with no row is on. Linked by channel ID, so a rename or a move keeps them.
"""

SQL = """
CREATE TABLE channel_features (
    channel_id INTEGER NOT NULL REFERENCES channels (id) ON DELETE CASCADE,
    feature    TEXT NOT NULL,
    enabled    INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    PRIMARY KEY (channel_id, feature)
) WITHOUT ROWID;
"""
