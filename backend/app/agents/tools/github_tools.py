"""READ-ONLY GitHub tools for the agents.

Every method issues a GET through GitHubClient (shared cache, rate-limit handling, error types). There is deliberately
no method that writes anything - no comments, no forks, no branches, no pull requests - and a run has a request
budget (AGENT_MAX_GITHUB_CALLS) so an agent can never burn through the shared GitHub quota.
Everything returned is plain JSON-like data, small enough to be saved in the workflow state.
"""
import base64
import re
from typing import List, Optional

from ...config import settings
from ...github_client import GitHubClient, GitHubError, GitHubNotFound
from ...skills_data import pick_query_languages
from ..errors import BudgetExceeded

FULL_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
SAFE_PATH = re.compile(r"^[\w .@+\-/\[\]()~=,]{1,300}$")
STAR_RANGE = {"beginner": "30..5000", "intermediate": "50..20000", "advanced": "100..100000"}
STOP = {"want", "would", "like", "contribute", "contributing", "project", "projects", "open", "source", "good", "first",
        "issue", "issues", "something", "with", "that", "from", "about", "some", "help", "find", "looking", "work", "working"}


def valid_full_name(value: str) -> str:
    if not isinstance(value, str) or not FULL_NAME.match(value) or ".." in value:
        raise ValueError("Invalid repository name")
    return value


def valid_path(value: str) -> str:
    if not isinstance(value, str) or not SAFE_PATH.match(value) or value.startswith("/") or ".." in value.split("/"):
        raise ValueError("Invalid file path")
    return value


def goal_words(goal: str, limit: int = 2) -> List[str]:
    """Up to two plain words from the user's goal text for the GitHub search. Only [a-z0-9+#.-] survive, so the text can
    never smuggle in a search qualifier such as `user:` or `org:`."""
    words = []
    for word in re.findall(r"[a-z][a-z0-9+#.-]{2,24}", (goal or "").lower()):
        if word not in STOP and word not in words:
            words.append(word)
    return words[:limit]


def _decode(content: dict, max_bytes: int) -> Optional[str]:
    if not isinstance(content, dict) or content.get("encoding") != "base64":
        return None
    try:
        return base64.b64decode(content.get("content", "")).decode("utf-8", "replace")[:max_bytes]
    except (ValueError, TypeError):
        return None


class GitHubTools:
    def __init__(self, client: GitHubClient, max_calls: Optional[int] = None):
        self.client = client
        self.max_calls = settings.AGENT_MAX_GITHUB_CALLS if max_calls is None else max_calls
        self.calls = 0

    def _get(self, path: str, params: Optional[dict] = None):
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"This run reached its limit of {self.max_calls} GitHub requests.")
        self.calls += 1
        return self.client._get(path, params or {})

    @staticmethod
    def _slim_repo(item: dict) -> dict:
        lic = item.get("license") or {}
        return {"full_name": item["full_name"], "url": item["html_url"], "description": item.get("description") or "",
                "language": item.get("language") or "", "stars": item.get("stargazers_count", 0), "forks": item.get("forks_count", 0),
                "topics": item.get("topics", []), "open_issues": item.get("open_issues_count", 0),
                "pushed_at": item.get("pushed_at") or "", "default_branch": item.get("default_branch") or "main",
                "archived": bool(item.get("archived")), "disabled": bool(item.get("disabled")),
                "has_issues": item.get("has_issues", True), "license": lic.get("spdx_id") or lic.get("name") or ""}

    # ---------------------------------------------------------------- discovery
    def search_repositories(self, profile: dict, goal: str = "", broaden: bool = False, exclude=(), limit: int = 10) -> List[dict]:
        languages = pick_query_languages(profile.get("skills", []))
        keyword = (profile.get("interests") or [None])[0]
        extra = goal_words(goal)
        level = profile.get("experience_level", "beginner")
        stars = STAR_RANGE[level if level in STAR_RANGE else "beginner"]
        if broaden:                                                      # second attempt: wider on both sides
            lo, hi = stars.split("..")
            stars = f"{max(5, int(lo) // 3)}..{int(hi) * 4}"
        base = (f"help-wanted-issues:>0 stars:{stars} archived:false" if broaden
                else f"good-first-issues:>0 stars:{stars} archived:false")
        second_sort = "updated" if level == "beginner" else "stars"       # beginners: active small projects, not the giants
        queries = []
        if languages:
            for lang in languages[:2]:
                words = " ".join(([keyword] if keyword and not broaden else []) + extra[:1])
                if words:
                    queries.append((f"{words} language:{lang} {base}", None))
                queries.append((f"language:{lang} {base}", second_sort))
        else:
            words = " ".join([profile["skills"][0]] + extra[:1]) if profile.get("skills") else " ".join(extra) or "beginner"
            queries.append((f"{words} {base}", None))
        lists = []
        for q, sort in queries[:3]:
            params = {"q": q, "per_page": 10}
            if sort:
                params.update({"sort": sort, "order": "desc"})
            lists.append([self._slim_repo(i) for i in self._get("/search/repositories", params).get("items", [])])
        excluded, seen, out = set(exclude), set(), []
        for rank in range(10):                                           # round robin: every query contributes
            for lst in lists:
                if rank < len(lst):
                    repo = lst[rank]
                    if repo["full_name"] not in seen and repo["full_name"] not in excluded and repo["open_issues"] > 0:
                        seen.add(repo["full_name"])
                        out.append(repo)
        return out[:limit]

    # ---------------------------------------------------------------- repository
    def get_repo(self, full_name: str) -> dict:
        return self._slim_repo(self._get(f"/repos/{valid_full_name(full_name)}"))

    def get_languages(self, full_name: str) -> dict:
        data = self._get(f"/repos/{valid_full_name(full_name)}/languages")
        return {k: int(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def get_readme(self, full_name: str, max_bytes: int = 24000) -> Optional[str]:
        try:
            return _decode(self._get(f"/repos/{valid_full_name(full_name)}/readme"), max_bytes)
        except GitHubNotFound:
            return None

    def get_tree(self, full_name: str, ref: str, max_entries: int = 6000) -> dict:
        """{'files': [{path,size}], 'truncated': bool}. One request for the whole file list of the branch."""
        data = self._get(f"/repos/{valid_full_name(full_name)}/git/trees/{ref}", {"recursive": "1"})
        files = [{"path": t["path"], "size": t.get("size", 0)} for t in data.get("tree", []) if t.get("type") == "blob"]
        return {"files": files[:max_entries], "truncated": bool(data.get("truncated")) or len(files) > max_entries}

    def get_file(self, full_name: str, path: str, ref: str = "", max_bytes: Optional[int] = None) -> Optional[str]:
        """Text of one file (None when it is missing, too large or not text)."""
        max_bytes = settings.AGENT_MAX_FILE_BYTES if max_bytes is None else max_bytes
        params = {"ref": ref} if ref else {}
        try:
            data = self._get(f"/repos/{valid_full_name(full_name)}/contents/{valid_path(path)}", params)
        except GitHubNotFound:
            return None
        if isinstance(data, list) or data.get("size", 0) > max_bytes * 4:
            return None
        return _decode(data, max_bytes)

    def list_open_pulls(self, full_name: str, per_page: int = 30) -> List[dict]:
        data = self._get(f"/repos/{valid_full_name(full_name)}/pulls", {"state": "open", "per_page": per_page})
        return [{"number": p["number"], "title": p.get("title", ""), "body": (p.get("body") or "")[:600]} for p in data]

    # ---------------------------------------------------------------- issues
    def list_issues(self, repo: dict, per_page: int = 30) -> List[dict]:
        valid_full_name(repo["full_name"])
        data = self._get(f"/repos/{repo['full_name']}/issues",
                         {"state": "open", "assignee": "none", "sort": "updated", "per_page": per_page})
        return [GitHubClient._slim_issue(i, repo) for i in data if "pull_request" not in i]

    def get_issue(self, full_name: str, number: int) -> dict:
        i = self._get(f"/repos/{valid_full_name(full_name)}/issues/{int(number)}")
        return {"number": i["number"], "title": i["title"], "url": i["html_url"], "state": i.get("state", "open"),
                "body": (i.get("body") or "")[:8000], "labels": [l["name"] for l in i.get("labels", []) if isinstance(l, dict)],
                "comments": i.get("comments", 0), "author": (i.get("user") or {}).get("login", ""),
                "assignees": [a.get("login", "") for a in i.get("assignees", [])], "created_at": i.get("created_at", ""),
                "updated_at": i.get("updated_at", ""), "is_pull_request": "pull_request" in i}

    def get_issue_comments(self, full_name: str, number: int, limit: int = 15) -> List[dict]:
        data = self._get(f"/repos/{valid_full_name(full_name)}/issues/{int(number)}/comments", {"per_page": limit})
        return [{"author": (c.get("user") or {}).get("login", ""), "association": c.get("author_association", ""),
                 "body": (c.get("body") or "")[:1500], "created_at": c.get("created_at", "")} for c in data[:limit]]


__all__ = ["GitHubTools", "GitHubError", "valid_full_name", "valid_path", "goal_words"]
