"""Disconnecting YouTube erases the comments to answer. They are public, so the refresh that
reads them with the API key would bring them back: the account remembers not to, until it is
connected again.
"""

SQL = """
ALTER TABLE accounts ADD COLUMN comments_stopped boolean NOT NULL DEFAULT false;
"""
