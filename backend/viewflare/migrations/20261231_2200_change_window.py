"""When the video of a change had last been read, for a video read once a day.

A title or thumbnail found changed then happened at any moment since, so the click-through rate
before the change stops at that reading.
"""

SQL = """
ALTER TABLE video_changes ADD COLUMN seen_before_at timestamptz;
"""
