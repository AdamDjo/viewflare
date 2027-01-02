"""Keep first syncs across worker restarts and share the Reporting API call limit."""

SQL = """
ALTER TABLE google_connections
    ADD COLUMN first_sync_at timestamptz,
    ADD COLUMN first_sync_error text,
    ADD COLUMN revenue_sync_at timestamptz,
    ADD COLUMN reporting_again_at timestamptz;

CREATE TABLE reporting_usage (
    id              boolean PRIMARY KEY DEFAULT true CHECK (id),
    window_at       timestamptz NOT NULL,
    requests        integer NOT NULL,
    retry_at        timestamptz,
    failures        integer NOT NULL DEFAULT 0
);
"""
