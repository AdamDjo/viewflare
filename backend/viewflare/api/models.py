"""What the forms of the interface send."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from viewflare.analytics import money
from viewflare.channels import connections
from viewflare.platforms import discord_api


class NewChannel(BaseModel):
    """What the "Add a channel" form sends. Empty strings count as not given."""

    name: str | None = None
    email_alias: str | None = None
    youtube_url: str | None = None
    tiktok_url: str | None = None
    instagram_url: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def blank_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ChannelUpdate(BaseModel):
    """Rename a channel, set its email address (empty removes it), or archive and restore it.

    Omitted fields stay.
    """

    name: str | None = None
    email_alias: str | None = None
    archived: bool | None = None


class FeatureUpdate(BaseModel):
    """Switch features on (True) or off (False) for a channel. Omitted features stay."""

    features: dict[str, bool]


class SwitchUpdate(BaseModel):
    """Turn a channel on (True) or off (False)."""

    on: bool


class NetworkUpdate(BaseModel):
    """Turn a network on (True) or off (False) for the whole app."""

    on: bool


class RpmRange(BaseModel):
    low: str = Field("", max_length=20)
    high: str = Field("", max_length=20)


class RpmUpdate(BaseModel):
    currency: str = Field(money.CURRENCY, max_length=3)
    video: RpmRange = RpmRange()
    short: RpmRange = RpmRange()


class GoogleClient(BaseModel):
    """The OAuth client pasted in the Google form."""

    client_id: str = Field(max_length=connections.MAX_VALUE_CHARS)
    client_secret: str = Field(max_length=connections.MAX_VALUE_CHARS, repr=False)


class MailboxLogin(BaseModel):
    """What the mailbox form sends. A blank password keeps the one already saved."""

    user: str = Field(max_length=254)
    password: str = Field(default="", max_length=512, repr=False)
    host: str = Field(default="", max_length=253)
    port: int = connections.DEFAULT_IMAP_PORT


class YouTubeKey(BaseModel):
    """The YouTube Data API key pasted in the assistant."""

    api_key: str = Field(max_length=connections.MAX_VALUE_CHARS, repr=False)


class DiscordSetup(BaseModel):
    """What the Discord form sends. A blank webhook URL keeps the one already saved."""

    webhook_url: str = Field(default="", max_length=connections.MAX_VALUE_CHARS, repr=False)
    time: str = Field(default=discord_api.DEFAULT_TIME, max_length=5)


class DiscordTest(BaseModel):
    """Send a test to this webhook URL, or to the saved one when blank."""

    webhook_url: str = Field(default="", max_length=connections.MAX_VALUE_CHARS, repr=False)


class InstagramToken(BaseModel):
    # Checked by `instagram.connect`, so a refusal never repeats it.
    token: str
    # The account picked when the token covers several.
    user_id: str | None = Field(None, max_length=64)


class YouTubeLink(BaseModel):
    youtube_url: str = Field(max_length=2048)


class AccountUpdate(BaseModel):
    """Move an account to another channel, or archive and restore it. Omitted fields stay."""

    channel_id: int | None = None
    archived: bool | None = None
