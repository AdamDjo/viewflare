"""Instagram through Meta's Unified login: its tokens are not renewed by ViewFlare, and Meta
does not say when they end, so neither date is kept."""

SQL = """
ALTER TABLE instagram_connections DROP COLUMN refreshed_at;
ALTER TABLE instagram_connections DROP COLUMN expires_at;
"""
