"""Uses the REAL pymongo driver pointed at a port where no MongoDB runs (no mongomock)."""
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app import database
from app.main import app
from app.auth.security import create_token
from conftest import VALID_PROFILE


def test_api_returns_503_when_mongodb_is_down(monkeypatch):
    monkeypatch.setattr(database, "_client", MongoClient("mongodb://127.0.0.1:1", serverSelectionTimeoutMS=400))
    with TestClient(app) as c:
        health = c.get("/api/health").json()
        assert health["database"] == "unreachable"
        # a signed-in user whose database goes down: the protected route reports 503, not a crash
        token = create_token("0" * 24)
        r = c.post("/api/recommendations", json={k: v for k, v in VALID_PROFILE.items() if k != "name"},
                   headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 503
        assert "Database is unavailable" in r.json()["detail"]
        # registering needs the database too
        r = c.post("/api/auth/register", json={"name": "Asha", "email": "a@example.com", "password": "Passw0rdOK"})
        assert r.status_code == 503
