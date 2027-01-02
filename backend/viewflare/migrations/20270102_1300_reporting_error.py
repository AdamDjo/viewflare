"""Keep a Reporting error separate from a delay or a Google connection error."""

SQL = """
ALTER TABLE google_connections ADD COLUMN reporting_error text;
"""
