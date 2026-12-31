"""A fair share of the YouTube quota for each user.

The owner can give one person another number of YouTube channels or of daily units than the
server's default; NULL means the default, which is kept in `server_settings`. `users` has no
row level security: only the owner's routes write these columns.
"""

SQL = """
ALTER TABLE users
    ADD COLUMN max_channels integer CHECK (max_channels >= 0),
    ADD COLUMN daily_units  integer CHECK (daily_units >= 0);
"""
