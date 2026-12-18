from app.config import settings
from conftest import VALID_PROFILE, register

# the request body no longer carries a name (it comes from the account)
PROFILE_BODY = {k: v for k, v in VALID_PROFILE.items() if k != "name"}


def test_health_reports_database(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["database"] == "connected"


def test_recommendation_flow_saves_to_database(client, logged_in):
    r = client.post("/api/recommendations", json=PROFILE_BODY)
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["returned"] == len(body["recommendations"]) > 0
    top = body["recommendations"][0]
    for key in ("match_score", "difficulty", "skills_to_learn", "issue_url", "score_breakdown", "reasons"):
        assert key in top
    scores = [x["match_score"] for x in body["recommendations"]]
    assert scores == sorted(scores, reverse=True)

    saved = client.get(f"/api/recommendations/{body['run_id']}")        # read back from the database
    assert saved.status_code == 200
    assert len(saved.json()["recommendations"]) == len(body["recommendations"])


def test_invalid_input_returns_422_with_field_errors(client, logged_in):
    r = client.post("/api/recommendations", json={"experience_level": "wizard", "skills": ["bad:skill"]})
    assert r.status_code == 422
    assert "experience_level" in r.json()["errors"] and "skills" in r.json()["errors"]


def test_empty_saved_profile_asks_for_skills(client, logged_in):
    r = client.post("/api/recommendations", json={})        # new account: no saved skills yet
    assert r.status_code == 422 and "skills" in r.json()["errors"]


def test_recommendations_use_saved_profile_when_body_is_empty(client, logged_in):
    client.patch("/api/users/me", json={"skills": ["Python", "Django"], "experience_level": "intermediate"})
    r = client.post("/api/recommendations")
    assert r.status_code == 200 and r.json()["meta"]["returned"] > 0


def test_unknown_run_id(client, logged_in):
    assert client.get("/api/recommendations/000000000000000000000000").status_code == 404
    assert client.get("/api/recommendations/nope").status_code == 422


def test_feedback_saved_and_validated(client, logged_in):
    run = client.post("/api/recommendations", json=PROFILE_BODY).json()
    ok = client.post("/api/feedback", json={"profile_id": run["profile_id"], "run_id": run["run_id"],
                                            "issue_url": run["recommendations"][0]["issue_url"], "helpful": True, "rating": 4, "comment": "nice"})
    assert ok.status_code == 201
    assert client.post("/api/feedback", json={}).status_code == 422
    assert client.post("/api/feedback", json={"rating": 9}).status_code == 422


def test_admin_requires_key(client):
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/stats", headers={"X-Admin-Key": "wrong"}).status_code == 401


def test_admin_stats_reflect_real_data(client, logged_in):
    run = client.post("/api/recommendations", json=PROFILE_BODY).json()
    client.post("/api/feedback", json={"profile_id": run["profile_id"], "rating": 5, "helpful": True})
    client.post("/api/feedback", json={"rating": 3, "helpful": False})
    h = {"X-Admin-Key": settings.ADMIN_KEY}
    stats = client.get("/api/admin/stats", headers=h).json()
    assert stats["total_profiles"] == 1 and stats["total_runs"] == 1 and stats["total_feedback"] == 2
    assert stats["average_rating"] == 4.0 and stats["helpful_yes"] == 1 and stats["helpful_no"] == 1
    assert {"skill": "python", "count": 1} in stats["top_skills"]
    assert len(client.get("/api/admin/feedback", headers=h).json()) == 2
    runs = client.get("/api/admin/runs", headers=h).json()
    assert runs[0]["name"] == "Asha Patel"


def test_no_results_message(client, logged_in):
    from app.main import get_github
    from conftest import FakeGitHub
    client.app.dependency_overrides[get_github] = lambda: FakeGitHub(issues=[])
    body = client.post("/api/recommendations", json=PROFILE_BODY).json()
    assert body["recommendations"] == [] and body["message"]


def test_github_errors_map_to_http_status(client, logged_in):
    from app.github_client import GitHubError, GitHubRateLimitError
    from app.main import get_github

    class Boom:
        def __init__(self, exc): self.exc = exc
        def find_candidates(self, *a, **k): raise self.exc

    client.app.dependency_overrides[get_github] = lambda: Boom(GitHubRateLimitError("limit"))
    assert client.post("/api/recommendations", json=PROFILE_BODY).status_code == 429
    client.app.dependency_overrides[get_github] = lambda: Boom(GitHubError("bad"))
    assert client.post("/api/recommendations", json=PROFILE_BODY).status_code == 502


def test_llm_is_skipped_when_disabled(client, logged_in):
    body = client.post("/api/recommendations", json={**PROFILE_BODY, "use_ai_summary": True}).json()
    assert body["meta"]["llm_used"] is False
    assert all(r["ai_summary"] is None for r in body["recommendations"])


def test_llm_failure_does_not_break_recommendations(client, logged_in, monkeypatch):
    import requests
    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_MODEL", "demo-model")
    monkeypatch.setattr(requests, "post", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("down")))
    r = client.post("/api/recommendations", json={**PROFILE_BODY, "use_ai_summary": True})
    assert r.status_code == 200 and r.json()["meta"]["llm_used"] is False
