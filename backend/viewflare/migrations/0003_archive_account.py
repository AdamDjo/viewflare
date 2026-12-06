"""archive an account on its own. An archived account keeps its channel and its
history; it is only hidden from the dashboard until it is restored.
"""

SQL = """
ALTER TABLE accounts ADD COLUMN archived_at TEXT;
"""
