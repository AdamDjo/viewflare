from fastapi.testclient import TestClient

from viewflare.app import create_app
from viewflare.config import Settings
from viewflare.db import connect


def make_client(tmp_path) -> TestClient:
    return TestClient(create_app(Settings(db_path=tmp_path / "viewflare.db")))


def test_startup_creates_database(tmp_path):
    with make_client(tmp_path):
        assert (tmp_path / "viewflare.db").exists()


def test_health(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_docs_are_served(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/docs")
    assert response.status_code == 200


def test_channels_lists_active_channels_only(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/channels").json() == []

        conn = connect(tmp_path / "viewflare.db")
        conn.execute("INSERT INTO channels (name, email_alias) VALUES ('Lore', 'lore@x.test')")
        conn.execute("INSERT INTO channels (name, archived_at) VALUES ('Old', datetime('now'))")
        conn.commit()
        conn.close()

        response = client.get("/api/channels")
    assert response.json() == [{"id": 1, "name": "Lore", "email_alias": "lore@x.test"}]


def test_built_interface_is_served_at_root(tmp_path):
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<title>ViewFlare</title>")
    app = create_app(Settings(db_path=tmp_path / "viewflare.db"), web_dir=web_dir)
    with TestClient(app) as client:
        assert "<title>ViewFlare</title>" in client.get("/").text
        assert client.get("/api/health").json()["status"] == "ok"


def test_root_is_404_without_built_interface(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "viewflare.db"), web_dir=tmp_path / "missing")
    with TestClient(app) as client:
        assert client.get("/").status_code == 404


def test_unknown_api_path_is_json_404_even_with_interface(tmp_path):
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<title>ViewFlare</title>")
    app = create_app(Settings(db_path=tmp_path / "viewflare.db"), web_dir=web_dir)
    with TestClient(app) as client:
        response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["detail"] == "No API endpoint at /api/nope"
