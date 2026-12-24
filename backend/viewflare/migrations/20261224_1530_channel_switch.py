"""A channel can be turned off for a while: its figures keep being recorded, but it gets no
conclusion or alert. NULL means on. Separate from `archived_at`, which hides the channel.
"""

SQL = """
ALTER TABLE channels ADD COLUMN off_at TEXT;
"""
