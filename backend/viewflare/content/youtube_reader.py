"""Public YouTube figures, asked 50 at a time and remembered for a few minutes.

Several users may follow the same channel: the worker hands one reader to all of them for a
round, so that each channel, video or comment page is asked for once. It holds public figures
only, in memory, keyed by YouTube's IDs, and knows nothing of who asked: each user stores
their own copy through their own connection.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from functools import partial

from viewflare.platforms import youtube

# An answer older than this is asked for again.
KEPT_SECONDS = 10 * 60
UNREADABLE = "YouTube sent a reply ViewFlare does not understand."
# What a failed call may raise: an API error, or a reply not shaped as documented.
_FAILURES = (youtube.YouTubeError, KeyError, TypeError, ValueError)


def _message(exc: Exception) -> str:
    return str(exc) if isinstance(exc, youtube.YouTubeError) else UNREADABLE


def filled(ids: Sequence[str], spare: Sequence[str]) -> list[str]:
    """`ids`, plus the `spare` ones that fit in the room their last call leaves.

    It depends on the request alone, never on what is remembered: what a user gets would
    otherwise tell them that someone else follows the same channel.
    """
    asked = dict.fromkeys(ids)
    room = -len(asked) % youtube.PAGE_SIZE
    return [*asked, *[i for i in dict.fromkeys(spare) if i not in asked][:room]]


class Reader:
    def __init__(self, api_key: str, spend: Callable[[], None]) -> None:
        """`spend` runs before each call: it counts the unit, or stops the call by raising."""
        self.api_key = api_key
        self.spend = spend
        # key: (when, answer, error message). A failure is remembered too: one round does
        # not pay for it once per user.
        self._known: dict[tuple, tuple[float, object, str | None]] = {}

    def _has(self, key: tuple) -> bool:
        found = self._known.get(key)
        return found is not None and time.monotonic() - found[0] < KEPT_SECONDS

    def _ask(self, call: Callable[[], object]) -> tuple[float, object, str | None]:
        try:
            self.spend()
            return time.monotonic(), call(), None
        except _FAILURES as exc:
            return time.monotonic(), None, _message(exc)

    def _batched(
        self, kind: str, fetch: Callable[[list[str], str], dict], ids: Sequence[str]
    ) -> tuple[dict, str | None]:
        missing = [i for i in dict.fromkeys(ids) if not self._has((kind, i))]
        for start in range(0, len(missing), youtube.PAGE_SIZE):
            batch = missing[start : start + youtube.PAGE_SIZE]
            when, found, error = self._ask(partial(fetch, batch, self.api_key))
            for i in batch:
                self._known[kind, i] = when, None if error else found.get(i), error
        answers, error = {}, None
        for i in ids:  # each was fresh above or has just been asked
            _, answer, failure = self._known[kind, i]
            if failure:
                error = error or failure
            else:
                answers[i] = answer
        return answers, error

    def channels(self, ids: Sequence[str]) -> tuple[dict, str | None]:
        """`ChannelStats` by channel ID, None for a channel that no longer exists. An ID whose
        call failed is left out, and the error says why."""
        return self._batched("channel", youtube.fetch_channels, ids)

    def videos(self, ids: Sequence[str], spare: Sequence[str] = ()) -> tuple[dict, str | None]:
        """`YouTubeVideo` by video ID, None for a video that is gone. `spare` videos are only
        read where a call for `ids` has room, first ones first. Same errors as `channels`."""
        return self._batched("video", youtube.fetch_videos, filled(ids, spare))

    def _one(self, key: tuple, call: Callable[[], object], since: float = 0):
        if not self._has(key) or self._known[key][0] < since:
            self._known[key] = self._ask(call)
        _, answer, error = self._known[key]
        if error:
            raise youtube.YouTubeError(error)
        return answer

    def uploads_page(
        self, playlist_id: str, page_token: str | None = None
    ) -> tuple[list[str], str | None]:
        return self._one(
            ("uploads", playlist_id, page_token),
            lambda: youtube.fetch_uploads_page(playlist_id, self.api_key, page_token),
        )

    def comment_threads(self, video_id: str) -> list[youtube.CommentThread]:
        # Never older than the comment count they are read for.
        video = self._known.get(("video", video_id))
        return self._one(
            ("comments", video_id),
            lambda: youtube.fetch_comment_threads(video_id, self.api_key),
            since=video[0] if video else 0,
        )
