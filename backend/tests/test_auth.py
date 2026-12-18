"""Sprint 1: registration, login, JWT sessions, GitHub OAuth, profile, dashboard and per-user data isolation."""
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app import database
from app.auth import github_oauth
from app.auth.security import create_token, hash_password, verify_password
from app.config import settings
from app.main import app, get_github
from conftest import FakeGitHub, register

PROFILE_BODY = {"experience_level": "beginner", "skills": ["Python", "Django"], "interests": ["web development"]}


def second_client():
    """A separate browser (own cookie jar) talking to the same app and database."""
    return TestClient(app)


# ---------- passwords ----------
def test_password_hash_roundtrip_and_format():
    h = hash_password("Passw0rdOK")
    assert h.startswith("scrypt$") and "Passw0rdOK" not in h
    assert verify_password("Passw0rdOK", h) and not verify_password("wrong", h)
    assert hash_password("Passw0rdOK") != h                       # random salt
    assert not verify_password("x", None) and not verify_password("x", "garbage")


# ---------- registration ----------
def test_register_creates_account_and_logs_in(client):
    r = client.post("/api/auth/register", json={"name": "Asha Patel", "email": " Asha@Example.COM ", "password": "Passw0rdOK"})
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["email"] == "asha@example.com" and "password_hash" not in user and "password" not in user
    assert "httponly" in r.headers["set-cookie"].lower()
    assert client.get("/api/auth/me").json()["user"]["id"] == user["id"]


def test_password_is_never_stored_in_plain_text(client):
    register(client)
    stored = database.get_db().users.find_one({})
    assert stored["password_hash"].startswith("scrypt$") and "Passw0rdOK" not in str(stored)


def test_register_validation_and_duplicates(client):
    bad = client.post("/api/auth/register", json={"name": "A", "email": "nope", "password": "short"})
    assert bad.status_code == 422 and {"name", "email", "password"} <= set(bad.json()["errors"])
    assert client.post("/api/auth/register", json={"name": "Asha", "email": "a@example.com", "password": "allletters"}).status_code == 422
    register(client)
    dup = second_client().post("/api/auth/register", json={"name": "Other", "email": "ASHA@example.com", "password": "Passw0rdOK"})
    assert dup.status_code == 409


# ---------- login / logout ----------
def test_login_success_and_failures(client):
    register(client)
    c2 = second_client()
    assert c2.get("/api/auth/me").status_code == 401
    ok = c2.post("/api/auth/login", json={"email": "ASHA@example.com", "password": "Passw0rdOK"})
    assert ok.status_code == 200 and c2.get("/api/auth/me").status_code == 200
    wrong = second_client().post("/api/auth/login", json={"email": "asha@example.com", "password": "nope"})
    unknown = second_client().post("/api/auth/login", json={"email": "ghost@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]      # no hint whether the e-mail exists


def test_logout_clears_cookie(client, logged_in):
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401


# ---------- tokens ----------
def test_bearer_token_works_without_cookie(client, logged_in):
    token = create_token(logged_in["id"])
    c2 = second_client()
    assert c2.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_tampered_expired_and_foreign_tokens_are_rejected(client, logged_in):
    c2 = second_client()
    good = create_token(logged_in["id"])
    h = lambda t: {"Authorization": f"Bearer {t}"}
    assert c2.get("/api/auth/me", headers=h(good + "x")).status_code == 401
    expired = jwt.encode({"sub": logged_in["id"], "tv": 0, "exp": int(time.time()) - 10}, settings.JWT_SECRET, algorithm="HS256")
    assert c2.get("/api/auth/me", headers=h(expired)).status_code == 401
    wrong_key = jwt.encode({"sub": logged_in["id"], "tv": 0, "exp": int(time.time()) + 600}, "x" * 40, algorithm="HS256")
    assert c2.get("/api/auth/me", headers=h(wrong_key)).status_code == 401
    unsigned = jwt.encode({"sub": logged_in["id"], "tv": 0, "exp": int(time.time()) + 600}, None, algorithm="none")
    assert c2.get("/api/auth/me", headers=h(unsigned)).status_code == 401
    assert c2.get("/api/auth/me", headers=h(create_token("0" * 24))).status_code == 401      # user does not exist


# ---------- protected routes ----------
@pytest.mark.parametrize("method,path", [
    ("get", "/api/auth/me"), ("get", "/api/dashboard"), ("get", "/api/users/me"), ("patch", "/api/users/me"),
    ("post", "/api/users/me/password"), ("post", "/api/recommendations"), ("post", "/api/feedback"),
    ("get", "/api/recommendations/000000000000000000000000"),
])
def test_protected_routes_need_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


# ---------- profile ----------
def test_profile_update_saves_skills_interests_and_experience(client, logged_in):
    r = client.patch("/api/users/me", json={"experience_level": "advanced", "skills": ["JS", "Python", "python"],
                                            "interests": ["DevOps"], "bio": "  I like CI  "})
    assert r.status_code == 200
    u = r.json()["user"]
    assert u["experience_level"] == "advanced" and u["skills"] == ["javascript", "python"]
    assert u["interests"] == ["devops"] and u["bio"] == "I like CI"
    assert client.get("/api/users/me").json()["user"]["skills"] == ["javascript", "python"]       # persisted


def test_profile_update_validation_and_partial_update(client, logged_in):
    assert client.patch("/api/users/me", json={"skills": ["bad:skill"]}).status_code == 422
    assert client.patch("/api/users/me", json={"experience_level": "god"}).status_code == 422
    assert client.patch("/api/users/me", json={"skills": ["x"] * 11}).status_code == 422
    client.patch("/api/users/me", json={"skills": ["python"]})
    client.patch("/api/users/me", json={"name": "New Name"})                  # does not wipe the skills
    u = client.get("/api/users/me").json()["user"]
    assert u["name"] == "New Name" and u["skills"] == ["python"]


def test_profile_update_cannot_touch_protected_fields(client, logged_in):
    client.patch("/api/users/me", json={"email": "evil@example.com", "password_hash": "x", "github_id": 1, "token_version": 99})
    stored = database.get_db().users.find_one({})
    assert stored["email"] == "asha@example.com" and stored["password_hash"].startswith("scrypt$")
    assert "github_id" not in stored and stored["token_version"] == 0


# ---------- password change ----------
def test_change_password_logs_out_other_sessions(client, logged_in):
    other = second_client()
    other.post("/api/auth/login", json={"email": "asha@example.com", "password": "Passw0rdOK"})
    assert other.get("/api/auth/me").status_code == 200

    assert client.post("/api/users/me/password", json={"current_password": "wrong", "new_password": "NewPassw0rd"}).status_code == 403
    assert client.post("/api/users/me/password", json={"current_password": "Passw0rdOK", "new_password": "weak"}).status_code == 422
    assert client.post("/api/users/me/password", json={"current_password": "Passw0rdOK", "new_password": "NewPassw0rd"}).status_code == 200

    assert client.get("/api/auth/me").status_code == 200          # this browser got a fresh token
    assert other.get("/api/auth/me").status_code == 401           # the old token is dead
    assert second_client().post("/api/auth/login", json={"email": "asha@example.com", "password": "NewPassw0rd"}).status_code == 200
    assert second_client().post("/api/auth/login", json={"email": "asha@example.com", "password": "Passw0rdOK"}).status_code == 401


# ---------- dashboard & per-user isolation ----------
def test_dashboard_shows_only_own_data(client, logged_in):
    client.post("/api/recommendations", json=PROFILE_BODY)
    client.post("/api/recommendations", json=PROFILE_BODY)

    bob = second_client()
    register(bob, name="Bob Kumar", email="bob@example.com")
    bob.post("/api/recommendations", json=PROFILE_BODY)

    mine = client.get("/api/dashboard").json()
    assert mine["user"]["email"] == "asha@example.com"
    assert mine["stats"]["total_runs"] == 2 and len(mine["recent_runs"]) == 2
    assert mine["recent_runs"][0]["top_title"] and mine["recent_runs"][0]["skills"]
    theirs = bob.get("/api/dashboard").json()
    assert theirs["stats"]["total_runs"] == 1
    assert {r["run_id"] for r in mine["recent_runs"]}.isdisjoint({r["run_id"] for r in theirs["recent_runs"]})


def test_user_cannot_read_another_users_run(client, logged_in):
    run = client.post("/api/recommendations", json=PROFILE_BODY).json()
    assert client.get(f"/api/recommendations/{run['run_id']}").status_code == 200
    bob = second_client()
    register(bob, name="Bob Kumar", email="bob@example.com")
    assert bob.get(f"/api/recommendations/{run['run_id']}").status_code == 404        # looks like it does not exist


def test_user_cannot_attach_feedback_to_another_users_records(client, logged_in):
    run = client.post("/api/recommendations", json=PROFILE_BODY).json()
    bob = second_client()
    register(bob, name="Bob Kumar", email="bob@example.com")
    stolen = bob.post("/api/feedback", json={"run_id": run["run_id"], "helpful": True})
    assert stolen.status_code == 404
    stolen = bob.post("/api/feedback", json={"profile_id": run["profile_id"], "helpful": True})
    assert stolen.status_code == 404
    assert client.post("/api/feedback", json={"run_id": run["run_id"], "profile_id": run["profile_id"], "helpful": True}).status_code == 201
    assert bob.post("/api/feedback", json={"helpful": True}).status_code == 201       # general feedback is fine


def test_records_are_stamped_with_the_owner(client, logged_in):
    run = client.post("/api/recommendations", json=PROFILE_BODY).json()
    db = database.get_db()
    assert str(db.recommendation_runs.find_one({})["user_id"]) == logged_in["id"]
    assert str(db.profiles.find_one({})["user_id"]) == logged_in["id"]
    client.post("/api/feedback", json={"run_id": run["run_id"], "helpful": False})
    assert str(db.feedback.find_one({})["user_id"]) == logged_in["id"]


def test_admin_api_still_uses_admin_key_not_user_login(client, logged_in):
    assert client.get("/api/admin/stats").status_code == 401          # a normal user is not an admin
    stats = client.get("/api/admin/stats", headers={"X-Admin-Key": settings.ADMIN_KEY}).json()
    assert stats["total_users"] == 1


# ---------- GitHub OAuth ----------
@pytest.fixture
def github_on(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(settings, "GITHUB_REDIRECT_URI", "http://localhost:3000/api/auth/github/callback")


def fake_github(monkeypatch, profile):
    monkeypatch.setattr(github_oauth, "exchange_code", lambda code: "gh-token")
    monkeypatch.setattr(github_oauth, "fetch_github_profile", lambda token: profile)


GH = {"id": 4242, "login": "octo", "name": "Octo Cat", "avatar_url": "https://avatars.example/o.png", "email": "octo@example.com"}


def start_oauth(client):
    r = client.get("/api/auth/github/login", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("https://github.com/login/oauth/authorize")
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["client_id"] == ["cid"] and "client_secret" not in q and q["scope"] == [settings.GITHUB_LOGIN_SCOPE] and "repo" in settings.GITHUB_LOGIN_SCOPE.split()
    return q["state"][0]


def test_github_providers_flag_and_disabled_login(client):
    assert client.get("/api/auth/providers").json() == {"github": False}
    assert client.get("/api/auth/github/login", follow_redirects=False).status_code == 503


def test_github_login_creates_account_and_session(client, github_on, monkeypatch):
    assert client.get("/api/auth/providers").json() == {"github": True}
    fake_github(monkeypatch, GH)
    state = start_oauth(client)
    r = client.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/dashboard"
    me = client.get("/api/auth/me").json()["user"]
    assert me["github_login"] == "octo" and me["email"] == "octo@example.com" and me["has_password"] is False
    # signing in again reuses the same account
    c2 = second_client()
    state = start_oauth(c2)
    c2.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert c2.get("/api/auth/me").json()["user"]["id"] == me["id"]
    assert database.get_db().users.count_documents({}) == 1


def test_github_callback_rejects_bad_state(client, github_on, monkeypatch):
    fake_github(monkeypatch, GH)
    start_oauth(client)
    forged = client.get("/api/auth/github/callback?code=abc&state=forged", follow_redirects=False)
    assert forged.status_code == 302 and forged.headers["location"].startswith("/login?error=")
    no_cookie = second_client().get("/api/auth/github/callback?code=abc&state=forged", follow_redirects=False)
    assert no_cookie.headers["location"].startswith("/login?error=")
    assert client.get("/api/auth/me").status_code == 401


def test_github_callback_handles_denied_and_failed_exchange(client, github_on, monkeypatch):
    state = start_oauth(client)
    denied = client.get(f"/api/auth/github/callback?error=access_denied&state={state}", follow_redirects=False)
    assert denied.headers["location"].startswith("/login?error=")

    def boom(code):
        raise github_oauth.GitHubOAuthError("bad code")
    monkeypatch.setattr(github_oauth, "exchange_code", boom)
    state = start_oauth(client)
    failed = client.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert failed.headers["location"].startswith("/login?error=")
    assert client.get("/api/auth/me").status_code == 401


def test_github_login_does_not_take_over_a_password_account(client, github_on, monkeypatch):
    register(client, email="octo@example.com")                         # existing password account with the same e-mail
    attacker = second_client()
    fake_github(monkeypatch, GH)
    state = start_oauth(attacker)
    r = attacker.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"].startswith("/login?error=")
    assert attacker.get("/api/auth/me").status_code == 401
    assert database.get_db().users.count_documents({}) == 1


def test_github_user_without_email_can_still_sign_in_and_has_no_password(client, github_on, monkeypatch):
    fake_github(monkeypatch, {**GH, "email": None})
    state = start_oauth(client)
    client.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert client.get("/api/auth/me").status_code == 200
    r = client.post("/api/users/me/password", json={"current_password": "x", "new_password": "NewPassw0rd"})
    assert r.status_code == 400
    assert client.post("/api/auth/login", json={"email": "octo@example.com", "password": "anything1"}).status_code == 401


def test_github_callback_alias_without_api_prefix(client, github_on, monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_REDIRECT_URI", "http://localhost:8000/auth/github/callback")
    fake_github(monkeypatch, GH)
    state = start_oauth(client)
    r = client.get(f"/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/dashboard"
    assert client.get("/api/auth/me").json()["user"]["github_login"] == "octo"
