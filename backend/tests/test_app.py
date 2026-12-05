from fastapi.testclient import TestClient

from viewflare.app import create_app
from viewflare.config import Settings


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
