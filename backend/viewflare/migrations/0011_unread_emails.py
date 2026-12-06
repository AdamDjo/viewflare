"""unread emails per channel alias (see emails.py). Only the last count is kept.
NULL until the mailbox has been read once for the channel.
"""

SQL = """
ALTER TABLE channels ADD COLUMN emails_unread INTEGER;
ALTER TABLE channels ADD COLUMN emails_checked_at TEXT;
"""
