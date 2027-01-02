import io
from urllib.error import HTTPError

import pytest

from viewflare.platforms import youtube
from viewflare.platforms.errors import public_reason


@pytest.mark.parametrize(
    ("said", "private"),
    [
        ("The request originates from 203.0.113.7 and is refused.", "203.0.113.7"),
        ("Blocked for 2001:db8:0:0:0:0:0:1 today", "2001:db8"),
        ("Blocked for 2001:db8::1 today", "2001:db8"),
        ("YouTube API has not been used in project 123456789012 before", "123456789012"),
        ("Enable it at https://console.example.com/apis?project=my-server", "my-server"),
    ],
)
def test_what_names_the_server_is_hidden(said, private):
    assert private not in public_reason(said)


def test_the_rest_of_the_message_stays():
    assert public_reason("Quota exceeded for 10:30.") == "Quota exceeded for 10:30."


def test_an_error_from_youtube_is_cleaned(monkeypatch):
    body = b'{"error": {"message": "IP 203.0.113.7 is not allowed"}}'

    def refuse(request, timeout):
        raise HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(body))

    monkeypatch.setattr(youtube, "urlopen", refuse)

    with pytest.raises(youtube.YouTubeError, match="not allowed") as raised:
        youtube.get_json("https://example.com", "key")
    assert "203.0.113.7" not in str(raised.value)
