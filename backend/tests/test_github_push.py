"""Sign in with GitHub -> pull from and push to the user's own repositories.

* sign-in stores the GitHub access token (encrypted) so no separate "connect" step is needed
* "Push to GitHub" is the ONLY thing that writes to GitHub; it needs an explicit confirmation, the user's own token and
  write permission, never force-pushes, never uploads secrets, and never deletes anything unless asked
* import / sync / delete still never write (see test_repositories.py)
GitHub is replaced by FakeGitHubGit, an in-memory imitation of the Git Data API.
"""
import base64
import hashlib
import json
import re
from datetime import timedelta

import pytest

from app import database
from app.auth import github_oauth
from app.config import settings
from app.repositories import github_connect, github_import
from app.repositories.github_push import git_blob_sha, is_secret_path
from app.store import utcnow
from test_repositories import FakeGitHubAPI, FakeResponse, SAMPLE, import_repo, make_zip, second_user, upload

TOKEN = "good-private-token-1234567890"


def sha(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()


class FakeGitHubGit(FakeGitHubAPI):
    """Reads (via FakeGitHubAPI) plus the write half of the Git Data API, kept in memory per repository."""

    def __init__(self):
        super().__init__(repos={})
        self.git = {}
        self.writes = []                   # (method, path, body)
        self.fail_patch = False
        self.add_repo("octo/hello", {p: c.encode() for p, c in SAMPLE.items()} | {"old.txt": b"old"})

    def add_repo(self, full, files, push=True, private=False):
        self.repos[full] = {"private": private, "push": push}
        g = self.git[full] = {"branches": {}, "commits": {}, "trees": {}, "blobs": {}}
        tree = {}
        for path, data in files.items():
            s = git_blob_sha(data)
            g["blobs"][s] = data
            tree[path] = {"mode": "100644", "type": "blob", "sha": s}
        tsha = sha(tree)
        g["trees"][tsha] = tree
        csha = sha({"tree": tsha, "parents": [], "m": "init"})
        g["commits"][csha] = {"tree": tsha, "parents": []}
        g["branches"]["main"] = csha

    def head(self, full, branch="main"):
        return self.git[full]["branches"][branch]

    def tree_of(self, full, branch="main"):
        g = self.git[full]
        return g["trees"][g["commits"][g["branches"][branch]]["tree"]]

    # ---- reads
    def get(self, url, headers=None, **kw):
        m = re.match(r"https://api\.github\.com/repos/([^/]+/[^/]+)/git/(.*)", url)
        if not m:
            if url.startswith("https://api.github.com/user/repos"):
                self.calls.append(("GET", url, dict(headers or {})))
                return FakeResponse(200, [{"full_name": k, "private": v["private"], "default_branch": "main", "description": "d",
                                           "language": "Python", "pushed_at": "2026-01-01T00:00:00Z", "fork": False,
                                           "permissions": {"push": v.get("push", True)}} for k, v in self.repos.items()])
            return super().get(url, headers, **kw)
        self.calls.append(("GET", url, dict(headers or {})))
        full, rest = m.group(1), m.group(2)
        g = self.git.get(full)
        if g is None:
            return FakeResponse(404, {"message": "Not Found"})
        if rest.startswith("ref/heads/"):
            b = rest[len("ref/heads/"):]
            return FakeResponse(200, {"object": {"sha": g["branches"][b]}}) if b in g["branches"] else FakeResponse(404, {"message": "Not Found"})
        if rest.startswith("commits/"):
            c = g["commits"][rest.split("/")[1]]
            return FakeResponse(200, {"tree": {"sha": c["tree"]}})
        if rest.startswith("trees/"):
            t = g["trees"][rest.split("/")[1].split("?")[0]]
            return FakeResponse(200, {"truncated": False, "tree": [{"path": p, **e} for p, e in t.items()]})
        return FakeResponse(404)

    # ---- writes
    def _auth_ok(self, headers):
        token = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        return token in self.valid_tokens

    def post(self, url, headers=None, json=None, **kw):
        self.calls.append(("POST", url, dict(headers or {})))
        self.writes.append(("POST", url.replace("https://api.github.com", ""), json))
        if not self._auth_ok(headers):
            return FakeResponse(401, {"message": "Bad credentials"})
        if url.endswith("/user/repos"):
            full = f"octocat/{json['name']}"
            self.add_repo(full, {"README.md": b"# " + json["name"].encode()}, private=json["private"])
            return FakeResponse(201, {"full_name": full, "name": json["name"], "owner": {"login": "octocat"}, "default_branch": "main"})
        m = re.match(r"https://api\.github\.com/repos/([^/]+/[^/]+)/git/(\w+)$", url)
        full, kind = m.group(1), m.group(2)
        g = self.git[full]
        if kind == "blobs":
            data = base64.b64decode(json["content"])
            s = git_blob_sha(data)
            g["blobs"][s] = data
            return FakeResponse(201, {"sha": s})
        if kind == "trees":
            tree = dict(g["trees"][json["base_tree"]])
            for e in json["tree"]:
                if e["sha"] is None:
                    tree.pop(e["path"], None)
                else:
                    tree[e["path"]] = {"mode": e["mode"], "type": "blob", "sha": e["sha"]}
            s = sha(tree)
            g["trees"][s] = tree
            return FakeResponse(201, {"sha": s})
        if kind == "commits":
            s = sha({"tree": json["tree"], "parents": json["parents"], "m": json["message"]})
            g["commits"][s] = {"tree": json["tree"], "parents": json["parents"], "message": json["message"]}
            return FakeResponse(201, {"sha": s})
        if kind == "refs":
            b = json["ref"].replace("refs/heads/", "")
            if b in g["branches"]:
                return FakeResponse(422, {"message": "Reference already exists"})
            g["branches"][b] = json["sha"]
            return FakeResponse(201, {"ref": json["ref"]})
        return FakeResponse(404)

    def patch(self, url, headers=None, json=None, **kw):
        self.calls.append(("PATCH", url, dict(headers or {})))
        self.writes.append(("PATCH", url.replace("https://api.github.com", ""), json))
        m = re.match(r"https://api\.github\.com/repos/([^/]+/[^/]+)/git/refs/heads/(.+)$", url)
        g = self.git[m.group(1)]
        old = g["branches"][m.group(2)]
        if self.fail_patch or (not json.get("force") and old not in g["commits"][json["sha"]]["parents"]):
            return FakeResponse(422, {"message": "Update is not a fast forward"})
        g["branches"][m.group(2)] = json["sha"]
        return FakeResponse(200, {})


@pytest.fixture
def ghw(monkeypatch):
    fake = FakeGitHubGit()
    monkeypatch.setattr(github_import.requests, "get", fake.get)
    monkeypatch.setattr(github_import.requests, "post", fake.post)
    monkeypatch.setattr(github_import.requests, "patch", fake.patch)
    return fake


def connect(logged_in, token=TOKEN):
    from bson import ObjectId
    from app.user_service import UserService
    UserService(database.get_db()).set_github_connection(ObjectId(logged_in["id"]), {
        "token_enc": github_connect.encrypt_token(token), "login": "octo", "scopes": ["repo"], "connected_at": utcnow()})


def push(client, repo_id, **body):
    return client.post(f"/api/repositories/{repo_id}/push", json={"confirm": True, **body})


def repo_of(client, repo_id):
    return client.get(f"/api/repositories/{repo_id}").json()["repository"]


def changed_project():
    """Differs from GitHub: app.py edited, new.txt added, old.txt not present, a secret that must never leave."""
    files = dict(SAMPLE)
    files["app.py"] = "print('edited')\n"
    files["new.txt"] = "brand new\n"
    files[".env"] = "SECRET_KEY=super-secret\n"
    return make_zip(files)


def writes(fake, kind=None):
    return [w for w in fake.writes if kind is None or w[1].endswith(kind)]


# ================================================================ sign-in connects the account
@pytest.fixture
def github_on(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(settings, "GITHUB_REDIRECT_URI", "http://localhost:3000/api/auth/github/callback")


def sign_in_with_github(client, monkeypatch, scopes):
    from urllib.parse import parse_qs, urlparse
    r = client.get("/api/auth/github/login", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert "repo" in q["scope"][0].split()                      # sign-in asks GitHub for repository access
    monkeypatch.setattr(github_oauth, "exchange_code", lambda code: "gho_signedintoken1234567890")
    monkeypatch.setattr(github_oauth, "fetch_github_profile", lambda t: {"id": 7, "login": "octo", "name": "Octo", "avatar_url": None,
                                                                          "email": "octo@example.com", "scopes": scopes})
    return client.get(f"/api/auth/github/callback?code=abc&state={q['state'][0]}", follow_redirects=False)


def test_signing_in_with_github_connects_the_account(client, github_on, monkeypatch):
    assert sign_in_with_github(client, monkeypatch, ["read:user", "user:email", "repo"]).headers["location"] == "/dashboard"
    info = client.get("/api/repositories/github/connection").json()
    assert info["connected"] is True and info["login"] == "octo"
    stored = database.get_db().users.find_one({})
    assert "gho_signedintoken1234567890" not in str(stored)                       # encrypted at rest
    assert github_connect.decrypt_token(stored["github_connection"]["token_enc"]) == "gho_signedintoken1234567890"
    assert "gho_signedintoken1234567890" not in client.get("/api/auth/me").text + client.get("/api/repositories").text


def test_sign_in_without_repo_permission_does_not_connect(client, github_on, monkeypatch):
    sign_in_with_github(client, monkeypatch, ["read:user", "user:email"])
    assert client.get("/api/auth/me").status_code == 200                           # still signed in
    assert client.get("/api/repositories/github/connection").json()["connected"] is False


def test_signing_in_again_refreshes_the_token(client, github_on, monkeypatch):
    sign_in_with_github(client, monkeypatch, ["repo"])
    monkeypatch.setattr(github_oauth, "exchange_code", lambda code: "gho_newtoken_abcdefghijklmn")
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(client.get("/api/auth/github/login", follow_redirects=False).headers["location"]).query)
    client.get(f"/api/auth/github/callback?code=abc&state={q['state'][0]}", follow_redirects=False)
    assert github_connect.user_token(database.get_db().users.find_one({})) == "gho_newtoken_abcdefghijklmn"


# ================================================================ pull: pick from my GitHub
def test_my_github_repositories_list_for_the_picker(client, logged_in, ghw):
    connect(logged_in)
    import_repo(client)
    rows = client.get("/api/repositories/github/repos").json()["repositories"]
    assert [r["full_name"] for r in rows] == ["octo/hello"] and rows[0]["already_imported"] is True and rows[0]["can_push"] is True
    assert ghw.methods() == {"GET"}


def test_picker_needs_a_connected_account(client, logged_in, ghw):
    r = client.get("/api/repositories/github/repos")
    assert r.status_code == 400 and "Sign in with GitHub" in r.json()["detail"]


def test_import_and_sync_use_the_signed_in_account_automatically(client, logged_in, ghw):
    connect(logged_in)
    ghw.repos["octo/secret"] = {"private": True}
    ghw.git["octo/secret"] = {}
    ghw.redirect_to = "https://codeload.github.com/octo/secret/legacy.zip/main?token=signed"
    rid = import_repo(client, "https://github.com/octo/secret").json()["repository"]["id"]       # no token pasted
    assert repo_of(client, rid)["status"] == "ready" and repo_of(client, rid)["github"]["access"] == "oauth"
    assert client.post(f"/api/repositories/{rid}/sync", json={}).status_code == 202
    assert ghw.writes == []                                                                       # pulling never writes


# ================================================================ push: the happy paths
def test_push_to_new_branch_is_the_safe_default(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    main_before = ghw.head("octo/hello")
    r = push(client, rid, target="octo/hello")
    assert r.status_code == 202
    p = repo_of(client, rid)["push"]
    assert p["status"] == "done" and p["target"] == "octo/hello" and p["branch"].startswith("repolens/update-")
    assert p["changed"] == 2 and p["deleted"] == 0 and p["excluded"] == [".env"] and p["url"].startswith("https://github.com/octo/hello/commit/")
    assert ghw.head("octo/hello") == main_before                                  # the user's main branch was NOT touched
    tree = ghw.tree_of("octo/hello", p["branch"])
    assert git_blob_sha(b"print('edited')\n") == tree["app.py"]["sha"] and "new.txt" in tree
    assert "old.txt" in tree and ".env" not in tree                               # nothing deleted, secret not uploaded
    assert len(writes(ghw, "/git/blobs")) == 2                                    # only the 2 changed files were uploaded
    assert ghw.git["octo/hello"]["commits"][ghw.head("octo/hello", p["branch"])]["parents"] == [main_before]


def test_push_straight_to_the_existing_branch_is_a_normal_fast_forward(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    before = ghw.head("octo/hello")
    push(client, rid, target="octo/hello", mode="existing_branch", message="Ship it")
    p = repo_of(client, rid)["push"]
    assert p["status"] == "done" and p["branch"] == "main" and ghw.head("octo/hello") != before
    assert ghw.git["octo/hello"]["commits"][ghw.head("octo/hello")]["message"] == "Ship it"
    patch = [w for w in ghw.writes if w[0] == "PATCH"][0]
    assert patch[2]["force"] is False                                             # never a force-push


def test_removed_files_are_deleted_on_github_only_when_asked(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    push(client, rid, target="octo/hello", mode="existing_branch", delete_removed=True)
    p = repo_of(client, rid)["push"]
    assert p["deleted"] == 1 and "old.txt" not in ghw.tree_of("octo/hello")


def test_pushing_identical_files_makes_no_commit(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=make_zip({p: c.encode() for p, c in SAMPLE.items()} | {"old.txt": "old"})).json()["repository"]["id"]
    main_before = ghw.head("octo/hello")
    push(client, rid, target="octo/hello", mode="existing_branch")
    p = repo_of(client, rid)["push"]
    assert p["status"] == "done" and "Nothing to push" in p["message"] and ghw.head("octo/hello") == main_before
    assert writes(ghw) == []


def test_imported_repository_pushes_back_to_its_original_by_default(client, logged_in, ghw):
    connect(logged_in)
    rid = import_repo(client).json()["repository"]["id"]
    assert push(client, rid).status_code == 202                                   # no target needed: it remembers where it came from
    assert repo_of(client, rid)["push"]["target"] == "octo/hello"


def test_create_a_new_github_repository_from_an_uploaded_project(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    assert push(client, rid, create={"name": "my-new-project", "private": True}).status_code == 202
    p = repo_of(client, rid)["push"]
    assert p["status"] == "done" and p["target"] == "octocat/my-new-project" and p["branch"] == "main"
    tree = ghw.tree_of("octocat/my-new-project")
    assert {"app.py", "new.txt", "README.md"} <= set(tree) and ".env" not in tree
    assert ghw.repos["octocat/my-new-project"]["private"] is True


def test_a_failed_push_leaves_everything_as_it_was(client, logged_in, ghw, repo_storage):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    ghw.fail_patch = True                                                         # e.g. someone pushed to main meanwhile
    before = ghw.head("octo/hello")
    push(client, rid, target="octo/hello", mode="existing_branch")
    repo = repo_of(client, rid)
    assert repo["push"]["status"] == "failed" and "not a fast forward" in repo["push"]["message"]
    assert repo["status"] == "ready" and repo["version"] == 1 and ghw.head("octo/hello") == before
    ghw.fail_patch = False
    assert push(client, rid, target="octo/hello").status_code == 202              # can simply be retried


# ================================================================ push: guard rails
def test_push_requires_explicit_confirmation(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    for body in ({"target": "octo/hello"}, {"target": "octo/hello", "confirm": False}):
        r = client.post(f"/api/repositories/{rid}/push", json=body)
        assert r.status_code == 400 and "confirm" in r.json()["detail"].lower()
    assert ghw.writes == [] and ghw.calls == []                                   # nothing was written, GitHub was not even contacted


def test_push_needs_the_users_own_github_token(client, logged_in, ghw):
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    r = push(client, rid, target="octo/hello")
    assert r.status_code == 400 and "Sign in with GitHub" in r.json()["detail"]
    assert ghw.writes == [] and repo_of(client, rid)["push"] is None


def test_a_pasted_token_works_once_and_is_never_stored(client, logged_in, ghw):
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    r = push(client, rid, target="octo/hello", token=TOKEN)
    assert r.status_code == 202 and repo_of(client, rid)["push"]["status"] == "done"
    assert TOKEN not in r.text + json.dumps(repo_of(client, rid)) + json.dumps(list(database.get_db().repositories.find()), default=str)
    assert TOKEN not in json.dumps(list(database.get_db().users.find()), default=str)


def test_no_write_permission_means_no_push(client, logged_in, ghw):
    connect(logged_in)
    ghw.add_repo("someone/else", {"a.txt": b"x"}, push=False)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    r = push(client, rid, target="someone/else")
    assert r.status_code == 403 and "cannot write" in r.json()["detail"]
    assert ghw.writes == [] and repo_of(client, rid)["push"] is None


def test_rejected_token_and_missing_repository(client, logged_in, ghw):
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    assert push(client, rid, target="octo/hello", token="bad-token-that-is-long-enough-123456").status_code == 401
    connect(logged_in)
    assert push(client, rid, target="octo/does-not-exist").status_code == 404
    assert push(client, rid, target="octo/hello", mode="existing_branch", base_branch="nope").status_code == 202
    assert "does not exist" in repo_of(client, rid)["push"]["message"]


@pytest.mark.parametrize("body", [{"target": "https://evil.com/a/b"}, {"target": "x"}, {"new_branch": "../x"}, {"new_branch": "a..b"},
                                  {"base_branch": "bad branch"}, {"create": {"name": "../x"}}, {"mode": "force"}])
def test_push_input_is_validated(client, logged_in, ghw, body):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    assert push(client, rid, **body).status_code == 422 and ghw.writes == []


def test_user_cannot_push_someone_elses_repository(client, logged_in, ghw):
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    other = second_user()
    connect({"id": other.get("/api/auth/me").json()["user"]["id"]})
    r = other.post(f"/api/repositories/{rid}/push", json={"confirm": True, "target": "octo/hello"})
    assert r.status_code == 404 and ghw.writes == []


def test_a_push_in_progress_blocks_update_and_delete(client, logged_in, ghw):
    rid = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"push": {"status": "running", "at": utcnow(), "target": "octo/hello"}}})
    assert client.delete(f"/api/repositories/{rid}").status_code == 409
    assert client.post(f"/api/repositories/{rid}/reupload", files={"file": ("x.zip", make_zip(SAMPLE), "application/zip")}).status_code == 409
    connect(logged_in)
    assert push(client, rid, target="octo/hello").status_code == 409
    database.get_db().repositories.update_one({}, {"$set": {"push.at": utcnow() - timedelta(hours=1)}})     # a crashed push is not stuck forever
    assert client.delete(f"/api/repositories/{rid}").status_code == 200


def test_cannot_push_while_still_processing(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"status": "processing"}})
    assert push(client, rid, target="octo/hello").status_code == 409


def test_interrupted_push_is_reported_after_restart(client, logged_in, ghw):
    from app.main import get_repo_service
    rid = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"push": {"status": "running", "at": utcnow(), "target": "octo/hello"}}})
    get_repo_service().recover_interrupted()
    assert repo_of(client, rid)["push"]["status"] == "failed"


def test_deleting_in_repolens_still_never_touches_github(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    push(client, rid, target="octo/hello", mode="existing_branch")
    snapshot = (dict(ghw.git["octo/hello"]["branches"]), len(ghw.calls))
    assert client.delete(f"/api/repositories/{rid}").status_code == 200
    assert (dict(ghw.git["octo/hello"]["branches"]), len(ghw.calls)) == snapshot   # pushed commit stays; delete made zero GitHub calls
    assert "app.py" in ghw.tree_of("octo/hello")


def test_token_only_goes_to_api_github_com(client, logged_in, ghw):
    connect(logged_in)
    rid = upload(client, data=changed_project()).json()["repository"]["id"]
    push(client, rid, target="octo/hello")
    assert ghw.calls and all(u.startswith("https://api.github.com/") for _, u, h in ghw.calls if "Authorization" in h)


# ================================================================ unit
@pytest.mark.parametrize("path,secret", [(".env", True), ("config/.env.production", True), (".env.local", True), ("id_rsa", True),
                                         ("keys/server.pem", True), ("a/b/token.key", True), (".npmrc", True), ("credentials.json", True),
                                         (".env.example", False), (".env.sample", False), ("src/environment.py", False),
                                         ("README.md", False), ("docs/keyboard.md", False), ("app.py", False)])
def test_secret_files_are_recognised(path, secret):
    assert is_secret_path(path) is secret


def test_git_blob_sha_matches_git():
    assert git_blob_sha(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"      # `echo hello | git hash-object --stdin`


def test_writes_to_github_exist_only_in_the_push_module():
    """Architecture guard: if someone adds a GitHub write elsewhere (import, sync, delete ...) this test fails."""
    from pathlib import Path
    import app as app_pkg
    # github_oauth.py: OAuth code exchange (POST to the OAuth endpoint); llm_helper.py: calls the AI API, not GitHub
    allowed = {"github_push.py", "github_oauth.py", "llm_helper.py"}
    offenders = []
    for path in Path(app_pkg.__file__).parent.rglob("*.py"):
        text = path.read_text()
        if path.name not in allowed and re.search(r"requests\.(post|put|patch|delete)\(|\"(POST|PUT|PATCH|DELETE)\":\s*requests", text):
            offenders.append(path.name)
    assert offenders == []
