from fastapi.testclient import TestClient

from backend.api.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body) == {"status", "app", "environment"}


def test_unknown_route_returns_404():
    assert client.get("/does-not-exist").status_code == 404
