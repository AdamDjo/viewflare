import pytest

from viewflare.platforms.links import (
    YOUTUBE_HANDLE,
    YOUTUBE_ID,
    YOUTUBE_USERNAME,
    LinkError,
    YouTubeRef,
    parse_instagram,
    parse_tiktok,
    parse_youtube,
)

CHANNEL_ID = "UC" + "a" * 22


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/@Lore", YouTubeRef(YOUTUBE_HANDLE, "@Lore")),
        ("youtube.com/@Lore/videos", YouTubeRef(YOUTUBE_HANDLE, "@Lore")),
        ("https://m.youtube.com/@Lore?si=abc", YouTubeRef(YOUTUBE_HANDLE, "@Lore")),
        ("  @Lore  ", YouTubeRef(YOUTUBE_HANDLE, "@Lore")),
        ("https://www.youtube.com/@caf%C3%A9", YouTubeRef(YOUTUBE_HANDLE, "@caf\u00e9")),
        (f"https://youtube.com/channel/{CHANNEL_ID}", YouTubeRef(YOUTUBE_ID, CHANNEL_ID)),
        ("https://www.youtube.com/user/lore", YouTubeRef(YOUTUBE_USERNAME, "lore")),
    ],
)
def test_parse_youtube(url, expected):
    assert parse_youtube(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/c/Lore",
        "https://www.youtube.com/watch?v=abc",
        "https://evil.example/@Lore",
        "https://notyoutube.com/@Lore",
        "https://www.youtube.com/channel/not-an-id",
    ],
)
def test_parse_youtube_rejects(url):
    with pytest.raises(LinkError):
        parse_youtube(url)


def test_parse_tiktok():
    assert parse_tiktok("https://www.tiktok.com/@lore.clips?lang=en") == "@lore.clips"
    with pytest.raises(LinkError):
        parse_tiktok("https://www.tiktok.com/lore")
    with pytest.raises(LinkError):
        parse_tiktok("https://www.instagram.com/@lore")


def test_parse_instagram():
    assert parse_instagram("instagram.com/lore_clips/") == "@lore_clips"
    for url in ("https://www.instagram.com/p/abc/", "https://www.instagram.com/", "tiktok.com/x"):
        with pytest.raises(LinkError):
            parse_instagram(url)
