"""A small fake of the GitHub REST API (GET only), plugged in underneath the REAL GitHubClient / GitHubTools, so the agent tests
exercise the real request building, caching hooks and error handling."""
import base64
import re
from datetime import datetime, timedelta, timezone


def iso(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Resp:
    def __init__(self, status, data, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}

    def json(self):
        return self._data


def repo_json(full, language="Python", stars=800, topics=("web",), description="A small web app", days=3, archived=False,
              open_issues=8, license="MIT"):
    return {"full_name": full, "html_url": f"https://github.com/{full}", "description": description, "language": language,
            "stargazers_count": stars, "forks_count": 10, "topics": list(topics), "open_issues_count": open_issues,
            "pushed_at": iso(days), "default_branch": "main", "archived": archived, "disabled": False, "has_issues": True,
            "license": {"spdx_id": license} if license else None}


def issue_json(number, title, body, labels=("good first issue",), comments=0, author="newbie", assignees=(), state="open"):
    return {"number": number, "title": title, "html_url": f"https://github.com/acme/webapp/issues/{number}", "body": body,
            "labels": [{"name": l} for l in labels], "comments": comments, "created_at": iso(20), "updated_at": iso(2),
            "user": {"login": author}, "state": state, "assignees": [{"login": a} for a in assignees]}


AUTH_PY = '''import hashlib

USERS = {}


def check_password(stored_hash, password):
    """Compare a password with the stored hash."""
    return stored_hash == hashlib.sha256(password.encode("ascii")).hexdigest()


def login(username, password):
    """Log a user in."""
    user = USERS.get(username)
    return user is not None and check_password(user["hash"], password)
'''
VIEWS_PY = '''def render_home(request):
    """Render the home page."""
    return "<h1>Home</h1>"
'''
README = """# Webapp

A small Flask web application for sharing notes with your team.

## Setup

```
pip install -r requirements.txt
pytest
```
"""
CONTRIBUTING = """# Contributing

Please add tests for every change. All pull requests must pass the test suite.
Run black before committing. Please sign off your commits (DCO).
"""
ISSUE_11_BODY = ("Login fails when the password contains non-ASCII characters such as accents.\n\n"
                 "Steps to reproduce:\n1. Register with the password `pässword`\n2. Try to log in\n\n"
                 "Expected: the login succeeds. Actual: UnicodeEncodeError raised in `check_password` (app/auth.py).\n"
                 "- [ ] encode passwords as UTF-8\n- [ ] add a regression test\n")


class GitHubWorld:
    """Install with monkeypatch.setattr('app.github_client.requests.get', world.get)."""

    def __init__(self):
        self.calls = []                                   # every requested path, in order
        self.failures = []                                # {"pattern", "status", "times", "message"}
        self.search_results = [repo_json("acme/webapp", topics=("web", "flask"), description="A Flask web app for notes")]
        self.repos = {"acme/webapp": repo_json("acme/webapp", topics=("web", "flask"), description="A Flask web app for notes")}
        self.languages = {"acme/webapp": {"Python": 9000, "HTML": 1000}}
        self.tree = ["README.md", "CONTRIBUTING.md", "LICENSE", "requirements.txt", "app/__init__.py", "app/auth.py", "app/views.py",
                     "tests/test_auth.py", ".github/workflows/ci.yml", "node_modules/x/index.js"]
        self.files = {"README.md": README, "CONTRIBUTING.md": CONTRIBUTING, "requirements.txt": "flask==3.0.0\npytest\n",
                      "app/auth.py": AUTH_PY, "app/views.py": VIEWS_PY, "app/__init__.py": ""}
        self.issues = [issue_json(11, "Login fails when the password contains non-ASCII characters", ISSUE_11_BODY, ("good first issue", "bug"), 1),
                       issue_json(12, "Improve things", "Would be nice.", ("help wanted",)),
                       issue_json(13, "Add dark mode to the settings page", "Add a dark theme toggle to settings. " * 6, ("good first issue",))]
        self.comments = {11: [{"user": {"login": "maint"}, "author_association": "MEMBER", "body": "Thanks! The bug is the ascii encode call.",
                               "created_at": iso(1)}], 12: [], 13: []}
        self.pulls = [{"number": 50, "title": "Dark mode for settings, closes #13", "body": ""}]

    def fail(self, pattern, status=502, times=1, message="Bad gateway", headers=None):
        self.failures.append({"pattern": pattern, "status": status, "times": times, "message": message, "headers": headers or {}})

    def count(self, pattern):
        return len([c for c in self.calls if re.search(pattern, c)])

    def get(self, url, headers=None, params=None, timeout=None):
        path = url.replace("https://api.github.com", "")
        self.calls.append(path)
        for f in self.failures:
            if f["times"] > 0 and re.search(f["pattern"], path):
                f["times"] -= 1
                return Resp(f["status"], {"message": f["message"]}, f["headers"])
        return self.route(path, params or {})

    def route(self, path, params):
        self.last_params = params
        if path == "/search/repositories":
            self.search_params = getattr(self, "search_params", []) + [params]
            return Resp(200, {"items": self.search_results})
        m = re.match(r"^/repos/([^/]+/[^/]+)(/.*)?$", path)
        if not m:
            return Resp(404, {"message": "Not Found"})
        full, rest = m.group(1), m.group(2) or ""
        if full not in self.repos:
            return Resp(404, {"message": "Not Found"})
        if rest == "":
            return Resp(200, self.repos[full])
        if rest == "/languages":
            return Resp(200, self.languages.get(full, {}))
        if rest == "/readme":
            return self._content(self.files.get("README.md"))
        if rest.startswith("/git/trees/"):
            return Resp(200, {"tree": [{"path": p, "type": "blob", "size": len(self.files.get(p, ""))} for p in self.tree], "truncated": False})
        if rest.startswith("/contents/"):
            return self._content(self.files.get(rest[len("/contents/"):]))
        if rest == "/pulls":
            return Resp(200, self.pulls)
        if rest == "/issues":
            return Resp(200, self.issues)
        n = re.match(r"^/issues/(\d+)(/comments)?$", rest)
        if n:
            number = int(n.group(1))
            if n.group(2):
                return Resp(200, self.comments.get(number, []))
            issue = next((i for i in self.issues if i["number"] == number), None)
            return Resp(200, issue) if issue else Resp(404, {"message": "Not Found"})
        return Resp(404, {"message": "Not Found"})

    @staticmethod
    def _content(text):
        if text is None:
            return Resp(404, {"message": "Not Found"})
        return Resp(200, {"encoding": "base64", "content": base64.b64encode(text.encode()).decode(), "size": len(text)})
