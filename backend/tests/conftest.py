"""Shared test setup.

IMPORTANT: most tests use `mongomock` (an in-memory imitation of MongoDB) because they must run on
any machine. Only test_db_unavailable.py uses the real pymongo driver. To test against a real
MongoDB server, run:  python scripts/check_db.py
"""
import sys
from pathlib import Path

import mongomock
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database                      # noqa: E402
from app.main import app, get_github          # noqa: E402


def make_issue(number=1, title="Fix typo in README", labels=("good first issue",), body="x" * 200,
               comments=1, lang="Python", stars=500, topics=("web",), description="A web framework",
               updated="2026-10-01T00:00:00Z", repo="acme/webapp"):
    return {
        "number": number, "title": title, "url": f"https://github.com/{repo}/issues/{number}",
        "body": body, "labels": list(labels), "comments": comments,
        "created_at": "2026-09-01T00:00:00Z", "updated_at": updated,
        "repo": {"full_name": repo, "url": f"https://github.com/{repo}", "description": description,
                 "language": lang, "stars": stars, "topics": list(topics), "open_issues": 10},
    }


class FakeGitHub:
    """Stands in for GitHubClient so API tests never touch the network."""
    api_calls = 2
    cache_hits = 0

    def __init__(self, issues=None):
        self.issues = issues if issues is not None else [
            make_issue(1, "Fix typo in README", ("good first issue", "documentation")),
            make_issue(2, "Rewrite the architecture of the parser", ("enhancement", "hard"), body="y" * 1800, comments=12),
            make_issue(3, "Add Django admin filter", ("help wanted",), lang="Python", topics=("django",)),
            make_issue(4, "Support Java 21 build", ("bug",), lang="Java", repo="acme/javalib"),
        ]

    def find_candidates(self, profile, max_repos=6, per_repo=30):
        repos = {i["repo"]["full_name"]: i["repo"] for i in self.issues}
        return list(repos.values()), self.issues


@pytest.fixture(autouse=True)
def mock_mongo(monkeypatch):
    """Swap the real MongoClient for an in-memory mongomock client."""
    monkeypatch.setattr(database, "_client", mongomock.MongoClient())
    yield


@pytest.fixture(autouse=True)
def repo_storage(monkeypatch, tmp_path):
    """Every test gets its own empty folder for repository files (Sprint 2), and no real GitHub token."""
    from app.config import settings
    monkeypatch.setattr(settings, "REPO_STORAGE_DIR", tmp_path / "repo-storage")
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")
    yield tmp_path / "repo-storage"


@pytest.fixture(autouse=True)
def offline_embeddings(monkeypatch):
    """Tests never download a model: the offline hashing embedder is used unless a test installs its own."""
    from app.config import settings
    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "hashing")
    yield


@pytest.fixture
def client():
    app.dependency_overrides[get_github] = lambda: FakeGitHub()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register(client, name="Asha Patel", email="asha@example.com", password="Passw0rdOK"):
    """Create an account; the TestClient keeps the login cookie, so later calls are made as that user."""
    r = client.post("/api/auth/register", json={"name": name, "email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["user"]


@pytest.fixture
def logged_in(client):
    """Registers and logs in a fresh user (Asha) on `client`; returns the user's public data."""
    return register(client)


VALID_PROFILE = {"name": "Asha Patel", "experience_level": "beginner",
                 "skills": ["Python", "JS", "Django"], "interests": ["web development"]}
