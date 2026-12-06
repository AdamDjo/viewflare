"""video length, to tell Shorts from long videos. NULL until the next refresh."""

SQL = """
ALTER TABLE videos ADD COLUMN duration_seconds INTEGER;
"""
