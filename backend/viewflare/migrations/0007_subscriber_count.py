"""the public subscriber count, read with each video refresh. NULL until then, or
when the creator hides it.
"""

SQL = """
ALTER TABLE accounts ADD COLUMN subscribers INTEGER;
"""
