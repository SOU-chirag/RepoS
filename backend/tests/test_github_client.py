"""GitHubClient tests with a fake `requests.get` (no network)."""
import pytest
import requests

from app import github_client
from app.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from app.store import MongoStore
from app import database


class FakeResp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


def repo_item(name="a/b", issues=5):
    return {"full_name": name, "html_url": f"https://github.com/{name}", "description": "d", "language": "Python",
            "stargazers_count": 100, "topics": ["x"], "open_issues_count": issues}


def issue_item(n, pr=False):
    item = {"number": n, "title": f"t{n}", "html_url": f"https://github.com/a/b/issues/{n}", "body": None,
            "labels": [{"name": "bug"}], "comments": 0, "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-02T00:00:00Z"}
    if pr:
        item["pull_request"] = {}
    return item


def test_rate_limit_raises_specific_error(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResp(403, {"message": "API rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}))
    with pytest.raises(GitHubRateLimitError) as exc:
        GitHubClient().search_repositories("x")
    assert "GITHUB_TOKEN" in str(exc.value)


def test_other_http_error(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResp(422, {"message": "Validation Failed"}))
    with pytest.raises(GitHubError) as exc:
        GitHubClient().search_repositories("x")
    assert "422" in str(exc.value)


def test_network_failure(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(requests, "get", boom)
    with pytest.raises(GitHubError) as exc:
        GitHubClient().search_repositories("x")
    assert "Could not reach GitHub" in str(exc.value)


def test_pull_requests_are_filtered_and_none_body_ok(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResp(200, [issue_item(1), issue_item(2, pr=True)]))
    repo = GitHubClient._slim_repo(repo_item())
    issues = GitHubClient().get_open_issues(repo)
    assert [i["number"] for i in issues] == [1]
    assert issues[0]["body"] == ""


def test_cache_prevents_second_http_call(monkeypatch):
    calls = []

    def fake_get(*a, **k):
        calls.append(1)
        return FakeResp(200, {"items": [repo_item()]})
    monkeypatch.setattr(requests, "get", fake_get)
    store = MongoStore(database.get_db())           # mongomock via conftest
    GitHubClient(cache=store).search_repositories("q")
    client2 = GitHubClient(cache=store)
    client2.search_repositories("q")
    assert len(calls) == 1 and client2.cache_hits == 1


def test_build_queries_limits_and_uses_language():
    q = GitHubClient.build_queries(["python", "java"], ["python", "java"], ["web development"])
    assert len(q) <= 3 and "language:python" in q[0][0] and "good-first-issues:>0" in q[0][0]
    q2 = GitHubClient.build_queries([], ["figma"], [])
    assert "figma" in q2[0][0]


def test_find_candidates_dedupes_and_limits(monkeypatch):
    def fake_get(url, **k):
        if "search/repositories" in url:
            return FakeResp(200, {"items": [repo_item("a/one"), repo_item("a/two"), repo_item("a/empty", issues=0)]})
        return FakeResp(200, [issue_item(1)])
    monkeypatch.setattr(requests, "get", fake_get)
    profile = {"skills": ["python"], "interests": []}
    repos, issues = GitHubClient().find_candidates(profile, max_repos=5)
    assert [r["full_name"] for r in repos] == ["a/one", "a/two"]       # duplicates and zero-issue repo removed
    assert len(issues) == 2
