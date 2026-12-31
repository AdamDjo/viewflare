"""Access to YouTube withdrawn on Google's side: the private figures read through it are
erased 7 days later unless the person connects again, as YouTube asks.

`withdrawn_at` is when Google first said the sign-in itself is gone; connecting again clears
it. `update_turns` keeps the date of the next such erasure for the owner's status page, and the
erasure log takes a line for it.
"""

SQL = """
ALTER TABLE google_connections ADD COLUMN withdrawn_at timestamptz;
ALTER TABLE update_turns ADD COLUMN figures_erased_by timestamptz;
ALTER TABLE erasure_log DROP CONSTRAINT erasure_log_kind_check;
ALTER TABLE erasure_log ADD CONSTRAINT erasure_log_kind_check
    CHECK (kind IN ('account', 'guest', 'sign_in', 'figures'));
"""
