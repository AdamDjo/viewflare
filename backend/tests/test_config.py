from pathlib import Path

import pytest

from viewflare.core.config import (
    DEFAULT_DATA_DIR,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEV_DATABASE_URL,
    load_settings,
)


def test_defaults_when_nothing_is_set():
    settings = load_settings({})
    assert settings.host == DEFAULT_HOST
    assert settings.port == DEFAULT_PORT
    assert settings.database_url == DEV_DATABASE_URL
    assert settings.data_dir == Path(DEFAULT_DATA_DIR)


def test_empty_values_fall_back_to_defaults():
    settings = load_settings(
        {"VIEWFLARE_HOST": "", "VIEWFLARE_PORT": " ", "VIEWFLARE_DATABASE_URL": ""}
    )
    assert settings.host == DEFAULT_HOST
    assert settings.port == DEFAULT_PORT


def test_values_are_read():
    settings = load_settings(
        {
            "VIEWFLARE_HOST": "0.0.0.0",
            "VIEWFLARE_PORT": "9000",
            "VIEWFLARE_DATABASE_URL": "postgresql://u@db/x",
        }
    )
    assert settings.host == "0.0.0.0"
    assert settings.port == 9000
    assert settings.database_url == "postgresql://u@db/x"


@pytest.mark.parametrize("port", ["abc", "0", "70000"])
def test_invalid_port_is_rejected(port):
    with pytest.raises(ValueError, match="VIEWFLARE_PORT"):
        load_settings({"VIEWFLARE_PORT": port})


def test_env_example_lists_every_setting():
    example = Path(__file__).parents[2] / ".env.example"
    lines = [line for line in example.read_text().splitlines() if line and not line.startswith("#")]
    assert lines == [
        "VIEWFLARE_HOST=",
        "VIEWFLARE_PORT=",
        "POSTGRES_PASSWORD=",
        "VIEWFLARE_DATABASE_URL=",
        "VIEWFLARE_DATA_DIR=",
        "VIEWFLARE_ACCOUNTS=",
        "VIEWFLARE_OWNER_EMAIL=",
        "VIEWFLARE_PUBLIC_URL=",
        "VIEWFLARE_BEHIND_PROXY=",
        "VIEWFLARE_PUBLIC_PAGES=",
        "VIEWFLARE_OPERATOR_NAME=",
        "VIEWFLARE_OPERATOR_COUNTRY=",
        "VIEWFLARE_CONTACT_EMAIL=",
        "VIEWFLARE_BACKUP_DAYS=",
        "VIEWFLARE_SIGN_IN_CLIENT_ID=",
        "VIEWFLARE_SIGN_IN_CLIENT_SECRET=",
        "VIEWFLARE_LOCAL_ONLY=",
        "TZ=",
        "YOUTUBE_API_KEY=",
        "VIEWFLARE_AUTO_REFRESH=",
        "VIEWFLARE_DEV_MODE=",
        "GOOGLE_CLIENT_ID=",
        "GOOGLE_CLIENT_SECRET=",
        "GOOGLE_REDIRECT_URI=",
        "TIKTOK_CLIENT_KEY=",
        "TIKTOK_CLIENT_SECRET=",
        "TIKTOK_REDIRECT_URI=",
        "VIEWFLARE_SECRET_KEY=",
        "IMAP_HOST=",
        "IMAP_PORT=",
        "IMAP_USER=",
        "IMAP_PASSWORD=",
        "DISCORD_WEBHOOK_URL=",
    ]


def test_discord_webhook_is_read_and_stays_out_of_repr():
    url = "https://discord.com/api/webhooks/1/" + "t" * 40
    settings = load_settings({"DISCORD_WEBHOOK_URL": url})
    assert settings.discord_webhook_url == url
    assert url not in repr(settings)


def test_imap_is_read_and_its_password_stays_out_of_repr():
    settings = load_settings(
        {"IMAP_HOST": "imap.example.com", "IMAP_USER": "me", "IMAP_PASSWORD": "pw"}
    )
    assert settings.imap_configured
    assert settings.imap_port == 993
    assert "pw" not in repr(settings)
    assert not load_settings({"IMAP_HOST": "imap.example.com"}).imap_configured


@pytest.mark.parametrize("port", ["abc", "0", "70000"])
def test_invalid_imap_port_is_rejected(port):
    with pytest.raises(ValueError, match="IMAP_PORT"):
        load_settings({"IMAP_PORT": port})


def test_youtube_api_key_is_read_but_never_shown():
    settings = load_settings({"YOUTUBE_API_KEY": " secret-key "})
    assert settings.youtube_api_key == "secret-key"
    assert "secret-key" not in repr(settings)


def test_dotenv_is_read_from_current_directory(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("VIEWFLARE_PORT=9100\n")
    monkeypatch.chdir(tmp_path)
    # setenv first so monkeypatch removes the value load_dotenv writes into os.environ.
    monkeypatch.setenv("VIEWFLARE_PORT", "")
    monkeypatch.delenv("VIEWFLARE_PORT")
    assert load_settings().port == 9100


def test_environment_wins_over_dotenv(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("VIEWFLARE_PORT=9100\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIEWFLARE_PORT", "9200")
    assert load_settings().port == 9200


@pytest.mark.parametrize(
    ("host", "local"), [("127.0.0.1", True), ("localhost", True), ("0.0.0.0", False)]
)
def test_is_local_only(host, local):
    assert load_settings({"VIEWFLARE_HOST": host}).is_local_only is local


@pytest.mark.parametrize("value", ["", "off"])
@pytest.mark.parametrize(("host", "local"), [("127.0.0.1", True), ("0.0.0.0", False)])
def test_local_only_follows_the_host_unless_declared(value, host, local):
    settings = load_settings({"VIEWFLARE_HOST": host, "VIEWFLARE_LOCAL_ONLY": value})
    assert settings.is_local_only is local


def test_local_only_can_be_declared_behind_a_published_port():
    settings = load_settings({"VIEWFLARE_HOST": "0.0.0.0", "VIEWFLARE_LOCAL_ONLY": "ON"})
    assert settings.is_local_only


def test_invalid_local_only_is_rejected():
    with pytest.raises(ValueError, match="VIEWFLARE_LOCAL_ONLY"):
        load_settings({"VIEWFLARE_LOCAL_ONLY": "yes please"})


def test_dev_mode_is_off_unless_turned_on():
    assert load_settings({}).dev_mode is False
    assert load_settings({"VIEWFLARE_DEV_MODE": ""}).dev_mode is False
    assert load_settings({"VIEWFLARE_DEV_MODE": "1"}).dev_mode is True


def test_auto_refresh_is_on_unless_turned_off():
    assert load_settings({}).auto_refresh is True
    assert load_settings({"VIEWFLARE_AUTO_REFRESH": "OFF"}).auto_refresh is False
    with pytest.raises(ValueError, match="VIEWFLARE_AUTO_REFRESH"):
        load_settings({"VIEWFLARE_AUTO_REFRESH": "maybe"})
