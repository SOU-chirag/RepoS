from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.main import app, settings, database
from conftest import register


def test_private_count(client, logged_in):
    assert client.get("/api/admin/online").status_code == 401
    with TestClient(app) as anonymous:
        assert anonymous.post("/api/presence").status_code == 401


def test_distinct_and_expired(client, logged_in):
    def fetch():
        r = client.get("/api/admin/online", headers={"X-Admin-Key": settings.ADMIN_KEY})
        assert r.headers["cache-control"] == "no-store"
        return r.json()
    assert fetch() == {"online": 0, "users": []}
    assert client.post("/api/presence").status_code == 204
    assert client.post("/api/presence", json={"page": "/repositories?tab=1"}).status_code == 204
    data = fetch()
    assert data["online"] == 1 and len(data["users"]) == 1
    assert data["users"][0]["page"] == "/repositories"
    assert "password_hash" not in data["users"][0]
    with TestClient(app) as second:
        register(second, name="Second User", email="second@example.org")
        assert second.post("/api/presence", json={"page": "/discover"}).status_code == 204
        data = fetch()
        assert data["online"] == 2 and {u["email"] for u in data["users"]} == {"asha@example.com", "second@example.org"}
        database.get_db().users.update_one({"email":"second@example.org"},
            {"$set":{"last_online_at":datetime.now(timezone.utc)-timedelta(seconds=61)}})
        data = fetch()
        assert data["online"] == 1 and [u["email"] for u in data["users"]] == ["asha@example.com"]
