"""The usual range behind a video's score.

`score_low` and `score_high` are the lower and upper quarter of the views its peers had at the
same age, over their median: the same scale as `score`. NULL until the next refresh.
"""

SQL = """
ALTER TABLE videos ADD COLUMN score_low REAL;
ALTER TABLE videos ADD COLUMN score_high REAL;
"""
