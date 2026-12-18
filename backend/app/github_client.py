"""GitHub REST API client: finds repositories and their open issues."""
import hashlib
import json

import requests

from .config import settings
from .skills_data import pick_query_languages


class GitHubError(Exception):
    """Any problem talking to GitHub."""


class GitHubNotFound(GitHubError):
    """404: the repository, file or issue does not exist (or is private)."""


class GitHubRateLimitError(GitHubError):
    """GitHub says we sent too many requests."""


class GitHubClient:
    BASE = "https://api.github.com"

    def __init__(self, token: str = "", cache=None, ttl_minutes: int = 60, timeout: int = 12):
        self.token = token
        self.cache = cache              # optional MongoStore (cache_get / cache_set)
        self.ttl = ttl_minutes
        self.timeout = timeout
        self.api_calls = 0              # real HTTP calls made
        self.cache_hits = 0

    # ---------- low level ----------
    def _headers(self):
        h = {"Accept": "application/vnd.github+json", "User-Agent": "RepoLens-MCA-Project",
             "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _get(self, path: str, params: dict):
        key = hashlib.sha1((path + json.dumps(params, sort_keys=True)).encode()).hexdigest()
        if self.cache:
            cached = self.cache.cache_get(key)
            if cached is not None:
                self.cache_hits += 1
                return cached
        try:
            self.api_calls += 1
            resp = requests.get(self.BASE + path, headers=self._headers(), params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise GitHubError("Could not reach GitHub. Check your internet connection and try again.") from exc

        if resp.status_code in (403, 429):
            message = ""
            try:
                message = resp.json().get("message", "")
            except ValueError:
                pass
            if resp.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in message.lower():
                hint = "" if self.token else " Add a GITHUB_TOKEN in the .env file to raise the limit."
                raise GitHubRateLimitError("GitHub API rate limit reached. Please wait a minute and try again." + hint)
            raise GitHubError(f"GitHub refused the request: {message or resp.status_code}")
        if resp.status_code != 200:
            try:
                message = resp.json().get("message", "")
            except ValueError:
                message = ""
            error = GitHubNotFound if resp.status_code == 404 else GitHubError
            raise error(f"GitHub API error {resp.status_code}: {message}")

        data = resp.json()
        if self.cache:
            self.cache.cache_set(key, data, self.ttl)
        return data

    # ---------- repositories ----------
    @staticmethod
    def _slim_repo(item: dict) -> dict:
        return {
            "full_name": item["full_name"], "url": item["html_url"],
            "description": item.get("description") or "", "language": item.get("language") or "",
            "stars": item.get("stargazers_count", 0), "topics": item.get("topics", []),
            "open_issues": item.get("open_issues_count", 0),
        }

    def search_repositories(self, query: str, sort=None, per_page: int = 10):
        params = {"q": query, "per_page": per_page}
        if sort:
            params.update({"sort": sort, "order": "desc"})
        data = self._get("/search/repositories", params)
        return [self._slim_repo(i) for i in data.get("items", [])]

    @staticmethod
    def build_queries(languages, skills, interests):
        """Return up to 3 (query, sort) pairs. Only repos that have 'good first issue' issues are searched."""
        base = "good-first-issues:>0 stars:20..30000 archived:false"   # skip tiny and giant "list" repos
        keyword = interests[0] if interests else None
        queries = []
        if languages:
            for lang in languages[:2]:
                if keyword:
                    queries.append((f"{keyword} language:{lang} {base}", None))
                queries.append((f"language:{lang} {base}", "stars"))
        else:  # user gave no programming language: search by skill/interest words
            words = skills[0] + (f" {keyword}" if keyword else "")
            queries.append((f"{words} {base}", None))
        return queries[:3]

    # ---------- issues ----------
    @staticmethod
    def _slim_issue(item: dict, repo: dict) -> dict:
        return {
            "number": item["number"], "title": item["title"], "url": item["html_url"],
            "body": (item.get("body") or "")[:2000],
            "labels": [l["name"] for l in item.get("labels", []) if isinstance(l, dict)],
            "comments": item.get("comments", 0),
            "created_at": item["created_at"], "updated_at": item["updated_at"],
            "repo": repo,
        }

    def get_open_issues(self, repo: dict, per_page: int = 30):
        params = {"state": "open", "assignee": "none", "sort": "updated", "per_page": per_page}
        data = self._get(f"/repos/{repo['full_name']}/issues", params)
        # the issues endpoint also returns pull requests; they carry a "pull_request" key
        return [self._slim_issue(i, repo) for i in data if "pull_request" not in i]

    # ---------- main entry ----------
    def find_candidates(self, profile: dict, max_repos: int = 6, per_repo: int = 30):
        languages = pick_query_languages(profile["skills"])
        queries = self.build_queries(languages, profile["skills"], profile["interests"])

        result_lists = [self.search_repositories(q, sort) for q, sort in queries]
        repos, seen = [], set()
        for rank in range(10):                    # round-robin so every query contributes
            for lst in result_lists:
                if rank < len(lst) and lst[rank]["full_name"] not in seen:
                    r = lst[rank]
                    seen.add(r["full_name"])
                    if r["open_issues"] > 0:
                        repos.append(r)
        repos = repos[:max_repos]

        issues = []
        for repo in repos:
            issues.extend(self.get_open_issues(repo, per_repo))
        return repos, issues


def get_github_client(cache=None) -> GitHubClient:
    return GitHubClient(token=settings.GITHUB_TOKEN, cache=cache, ttl_minutes=settings.CACHE_TTL_MINUTES)
