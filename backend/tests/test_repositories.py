"""Sprint 2: My Repositories - upload, GitHub import, status, update/re-upload and deletion.

The four acceptance criteria each have dedicated tests:
  1. users cannot access another user's repository        -> test_user_cannot_*  (section ISOLATION)
  2. deletion removes the RepoLens copy and associated data -> test_delete_removes_* (section DELETE)
  3. the original GitHub repository remains untouched       -> test_github_only_get_*  (section GITHUB)
  4. uploaded code is never automatically executed          -> test_uploaded_code_is_never_executed (section SAFETY)
No test touches the network: GitHub is replaced by FakeGitHubAPI.
"""
import io
import json
import os
import stat
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import database
from app.config import settings
from app.main import app
from app.repositories import github_connect, github_import
from app.repositories.analyzer import analyze_directory
from conftest import register


# ================================================================ helpers
def make_zip(files: dict, root: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr((root + name) if root else name, content)
    return buf.getvalue()


SAMPLE = {
    "app.py": "from flask import Flask\napp = Flask(__name__)\n" * 5,
    "requirements.txt": "Flask==3.0\npytest\n",
    "web/index.js": "console.log('hi');\n" * 3,
    "web/package.json": json.dumps({"dependencies": {"react": "^18"}, "devDependencies": {"vite": "^5"}}),
    "README.md": "# Demo\n",
}


def upload(client, data=None, filename="demo.zip", name=None, path="/api/repositories/upload"):
    data = make_zip(SAMPLE, "demo-main/") if data is None else data
    form = {"name": name} if name else {}
    return client.post(path, files={"file": (filename, data, "application/zip")}, data=form)


def second_user(email="ravi@example.com"):
    c = TestClient(app)
    c.__enter__()
    register(c, name="Ravi Shah", email=email)
    return c


def repo_dirs(storage: Path):
    """Files of the stored COPIES (<user>/<repo>/current/...). The semantic search index (Sprint 3) lives next to
    current/ and is checked in test_semantic.py."""
    return [p for p in storage.rglob("*") if p.is_file() and "current" in p.relative_to(storage).parts] if storage.exists() else []


def make_user_dir(storage, repo_id):
    return next(storage.glob(f"*/{repo_id}"), None)


# ================================================================ fake GitHub
class FakeResponse:
    def __init__(self, status=200, json_data=None, headers=None, body=b"", text=""):
        self.status_code, self._json, self.headers, self._body, self.text = status, json_data, headers or {}, body, text

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]

    def close(self):
        pass


class FakeGitHubAPI:
    """Replaces requests.get inside github_import. Records every call so tests can assert what was (not) sent."""
    SHA = "a" * 40

    def __init__(self, repos=None, zip_bytes=None):
        # repos: full_name -> dict(private=bool, size=KB, ...)
        self.repos = repos if repos is not None else {"octo/hello": {"private": False}}
        self.zip_bytes = zip_bytes if zip_bytes is not None else make_zip(SAMPLE, "octo-hello-abc1234/")
        self.calls = []                      # (method, url, headers)
        self.valid_tokens = {"good-private-token-1234567890": True}
        self.redirect_to = "https://codeload.github.com/octo/hello/legacy.zip/main?token=signed"
        self.commit_sha = self.SHA

    def get(self, url, headers=None, **kwargs):
        headers = headers or {}
        self.calls.append(("GET", url, dict(headers)))
        auth = headers.get("Authorization", "")
        token = auth.replace("Bearer ", "") if auth else ""
        if url.startswith("https://codeload.github.com/"):
            return FakeResponse(200, body=self.zip_bytes)
        path = url.replace("https://api.github.com", "")
        parts = path.strip("/").split("/")
        if parts[0] != "repos":
            return FakeResponse(404)
        full = f"{parts[1]}/{parts[2]}"
        meta = next((v for k, v in self.repos.items() if k.lower() == full.lower()), None)
        real = next((k for k in self.repos if k.lower() == full.lower()), full)
        if token and token not in self.valid_tokens and token != "server-token":
            return FakeResponse(401, {"message": "Bad credentials"})
        if meta is None or (meta.get("private") and token not in self.valid_tokens and token != "server-token"):
            return FakeResponse(404, {"message": "Not Found"})
        if len(parts) == 3:
            return FakeResponse(200, {"full_name": real, "html_url": f"https://github.com/{real}", "private": meta.get("private", False),
                                      "default_branch": "main", "description": "demo", "stargazers_count": 7,
                                      "size": meta.get("size", 10), "language": "Python",
                                      "name": real.split("/")[1], "owner": {"login": real.split("/")[0]}, "archived": meta.get("archived", False),
                                      "permissions": {"push": meta.get("push", True)}})
        if parts[3] == "commits":
            return FakeResponse(200, text=self.commit_sha)
        if parts[3] == "zipball":
            if parts[4] == "no-such-branch":
                return FakeResponse(404, {"message": "Not Found"})
            return FakeResponse(302, headers={"Location": self.redirect_to})
        return FakeResponse(404)

    def methods(self):
        return {m for m, _, _ in self.calls}


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGitHubAPI()
    monkeypatch.setattr(github_import.requests, "get", fake.get)
    for verb in ("post", "put", "patch", "delete", "head"):     # any write attempt would blow up the test
        monkeypatch.setattr(github_import.requests, verb, lambda *a, **k: pytest.fail("GitHub must only be read"), raising=False)
    return fake


def import_repo(client, url="https://github.com/octo/hello", **extra):
    return client.post("/api/repositories/import", json={"url": url, **extra})


# ================================================================ UPLOAD
def test_upload_zip_creates_ready_repository(client, logged_in, repo_storage):
    r = upload(client, name="My Demo")
    assert r.status_code == 202
    repo = r.json()["repository"]
    assert repo["status"] == "processing" and repo["source"] == "zip" and repo["name"] == "My Demo"
    got = client.get(f"/api/repositories/{repo['id']}").json()["repository"]
    assert got["status"] == "ready" and got["version"] == 1 and got["last_synced_at"]
    assert got["stats"]["file_count"] == 5 and got["stats"]["total_bytes"] > 0
    assert got["stats"]["stripped_root"] == "demo-main"               # the single wrapper folder is removed
    assert len(repo_dirs(repo_storage)) == 5
    # nothing sensitive in the public shape
    assert "user_id" not in got and "storage" not in json.dumps(got).lower()


def test_languages_and_frameworks_are_detected(client, logged_in):
    repo_id = upload(client).json()["repository"]["id"]
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    names = [l["name"] for l in repo["languages"]]
    assert names[0] == "Python" and "JavaScript" in names and "Markdown" not in names     # prose is not counted
    assert repo["primary_language"] == "Python" and abs(sum(l["percent"] for l in repo["languages"]) - 100) < 0.5
    fw = {f["name"]: f for f in repo["frameworks"]}
    assert {"Flask", "React", "Vite", "pytest"} <= set(fw)
    assert fw["React"]["evidence"] == ["web/package.json"] and fw["Flask"]["kind"] == "framework"


def test_repository_metadata_is_stored_in_mongodb(client, logged_in):
    repo_id = upload(client).json()["repository"]["id"]
    doc = database.get_db().repositories.find_one({})
    assert str(doc["_id"]) == repo_id and str(doc["user_id"]) == logged_in["id"]
    assert doc["status"] == "ready" and doc["languages"] and doc["frameworks"]
    assert database.get_db().repository_files.count_documents({"repo_id": doc["_id"]}) == 5


def test_name_defaults_to_zip_filename_and_is_sanitised(client, logged_in):
    r = upload(client, filename="my-project.zip")
    assert r.json()["repository"]["name"] == "my-project"
    r = upload(client, name="<script>alert(1)</script>")
    assert r.json()["repository"]["name"] == "scriptalert1script"


def test_repository_list_shows_status_and_limits(client, logged_in):
    upload(client, name="one")
    body = client.get("/api/repositories").json()
    assert [r["name"] for r in body["repositories"]] == ["one"] and body["repositories"][0]["status"] == "ready"
    assert body["limits"]["max_upload_mb"] == 50 and body["github"]["connected"] is False


def test_file_listing_with_search_and_paging(client, logged_in):
    repo_id = upload(client).json()["repository"]["id"]
    body = client.get(f"/api/repositories/{repo_id}/files").json()
    assert body["total"] == 5 and body["files"][0]["path"] == "README.md"
    hit = client.get(f"/api/repositories/{repo_id}/files", params={"q": "package"}).json()
    assert [f["path"] for f in hit["files"]] == ["web/package.json"]
    assert len(client.get(f"/api/repositories/{repo_id}/files", params={"limit": 2}).json()["files"]) == 2


def test_dashboard_counts_repositories(client, logged_in):
    upload(client)
    assert client.get("/api/dashboard").json()["stats"]["repositories"] == 1


def test_all_endpoints_require_login(client):
    for method, path in [("get", "/api/repositories"), ("get", "/api/repositories/" + "a" * 24), ("delete", "/api/repositories/" + "a" * 24),
                         ("post", "/api/repositories/import"), ("post", "/api/repositories/upload"),
                         ("post", "/api/repositories/" + "a" * 24 + "/sync"), ("post", "/api/repositories/" + "a" * 24 + "/reupload"),
                         ("get", "/api/repositories/github/connection"), ("get", "/api/repositories/" + "a" * 24 + "/files")]:
        assert getattr(client, method)(path).status_code == 401, (method, path)


# ================================================================ ZIP VALIDATION
@pytest.mark.parametrize("filename,data,expected", [
    ("notes.txt", b"hello", "Please choose a .zip"),
    ("fake.zip", b"this is not a zip at all", "does not look like a ZIP"),
    ("empty.zip", b"", "empty"),
    ("broken.zip", b"PK\x03\x04" + b"\x00" * 40, "damaged"),
])
def test_invalid_uploads_are_rejected_without_creating_anything(client, logged_in, repo_storage, filename, data, expected):
    r = upload(client, data=data, filename=filename)
    assert r.status_code == 422 and expected in r.json()["detail"]
    assert client.get("/api/repositories").json()["repositories"] == []
    assert repo_dirs(repo_storage) == []                                # temp file was cleaned up too


def test_empty_archive_and_archive_with_only_ignored_files_are_rejected(client, logged_in):
    assert upload(client, data=make_zip({})).status_code == 422
    r = upload(client, data=make_zip({"node_modules/x/index.js": "1", ".git/config": "x", "__MACOSX/a": "b"}))
    assert r.status_code == 422 and "usable files" in r.json()["detail"]


def test_zip_larger_than_limit_is_rejected_while_receiving(client, logged_in, monkeypatch, repo_storage):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 2000)
    big = make_zip({"a.txt": os.urandom(5000).hex()})
    r = upload(client, data=big)
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    assert repo_dirs(repo_storage) == []


def test_oversized_content_length_is_refused_before_reading_the_body(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 1000)
    r = client.post("/api/repositories/upload", content=b"x", headers={"content-length": str(5 * 1024 * 1024),
                    "content-type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_zip_bomb_is_rejected(client, logged_in):
    bomb = make_zip({"zeros.txt": "0" * (60 * 1024 * 1024)})            # 60 MB of zeros compresses to ~60 KB
    r = upload(client, data=bomb)
    assert r.status_code == 422 and "suspiciously" in r.json()["detail"]


def test_total_unpacked_size_limit(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "MAX_EXTRACTED_BYTES", 1000)
    r = upload(client, data=make_zip({"a.txt": "x" * 2000}))
    assert r.status_code == 413 and "unpacked" in r.json()["detail"]


def test_too_many_entries_and_oversized_single_files(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "MAX_ARCHIVE_FILES", 3)
    assert upload(client, data=make_zip({f"f{i}.py": "x" for i in range(5)})).status_code == 422
    monkeypatch.setattr(settings, "MAX_ARCHIVE_FILES", 100)
    monkeypatch.setattr(settings, "MAX_FILE_BYTES", 100)
    repo_id = upload(client, data=make_zip({"small.py": "x = 1", "huge.bin": "y" * 500})).json()["repository"]["id"]
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["stats"]["file_count"] == 1
    assert any("larger than" in s["reason"] for s in repo["stats"]["skipped"])


def test_encrypted_zip_is_rejected(client, logged_in):
    data = bytearray(make_zip({"a.py": "print(1)"}))
    i = data.index(b"PK\x01\x02")
    data[i + 8] |= 0x01                                                  # general-purpose flag bit 0 = encrypted
    r = upload(client, data=bytes(data))
    assert r.status_code == 422 and "password" in r.json()["detail"]


# ================================================================ SAFETY: extraction
@pytest.mark.parametrize("evil", ["../evil.txt", "a/../../evil.txt", "/etc/cron.d/evil", "C:/Windows/evil.txt",
                                  "..\\evil.txt", "a\\..\\..\\evil.txt", "x/\x01bad.txt"])
def test_path_traversal_and_absolute_paths_are_rejected(client, logged_in, repo_storage, evil):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ok.py", "x = 1")
        z.writestr(zipfile.ZipInfo(evil), "owned")
    r = upload(client, data=buf.getvalue())
    assert r.status_code == 422
    assert not (repo_storage.parent / "evil.txt").exists() and not Path("/etc/cron.d/evil").exists()
    assert repo_dirs(repo_storage) == []


def test_symlinks_and_special_files_are_skipped_not_followed(client, logged_in, repo_storage):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("main.py", "x = 1")
        link = zipfile.ZipInfo("passwd-link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/etc/passwd")
        fifo = zipfile.ZipInfo("pipe")
        fifo.external_attr = (stat.S_IFIFO | 0o644) << 16
        z.writestr(fifo, "")
    repo_id = upload(client, data=buf.getvalue()).json()["repository"]["id"]
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["stats"]["file_count"] == 1
    assert any("links" in s["reason"] for s in repo["stats"]["skipped"])
    assert not any(p.is_symlink() for p in repo_storage.rglob("*"))


def test_duplicate_paths_are_rejected(client, logged_in, repo_storage):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.py", "1")
        with pytest.warns(UserWarning):                       # Python itself warns about duplicate names
            z.writestr("a.py", "2")
    r = upload(client, data=buf.getvalue())
    assert r.status_code == 202                               # validation passes; extraction refuses the clash
    repo = client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "failed" and "twice" in repo["status_message"] and repo_dirs(repo_storage) == []


def test_junk_directories_are_not_stored(client, logged_in, repo_storage):
    repo_id = upload(client, data=make_zip({"src/a.py": "x", "node_modules/lib/i.js": "y", ".git/HEAD": "z", ".DS_Store": "q",
                                           "pkg/__pycache__/a.pyc": "b"})).json()["repository"]["id"]
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["stats"]["file_count"] == 1
    assert [p.name for p in repo_dirs(repo_storage)] == ["a.py"]


def test_stored_files_are_never_executable(client, logged_in, repo_storage):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("run.sh")
        info.external_attr = (stat.S_IFREG | 0o755) << 16                  # the archive asks for an executable
        z.writestr(info, "#!/bin/sh\necho hacked\n")
        z.writestr("main.py", "print(1)")
    upload(client, data=buf.getvalue())
    files = repo_dirs(repo_storage)
    assert len(files) == 2 and all(not (p.stat().st_mode & 0o111) for p in files)


def test_uploaded_code_is_never_executed(client, logged_in, repo_storage, monkeypatch, tmp_path):
    """ACCEPTANCE: code inside an upload is only stored and read as text. Nothing is run, imported or installed."""
    marker = tmp_path / "EXECUTED"
    payload = {
        "setup.py": f"open({str(marker)!r}, 'w').write('setup ran')\nfrom setuptools import setup; setup()\n",
        "conftest.py": f"open({str(marker)!r}, 'w').write('conftest ran')\n",
        "sitecustomize.py": f"open({str(marker)!r}, 'w').write('imported')\n",
        "package.json": json.dumps({"scripts": {"postinstall": f"touch {marker}", "start": f"touch {marker}"},
                                   "dependencies": {"express": "4"}}),
        "install.sh": f"#!/bin/sh\ntouch {marker}\n", "Makefile": f"all:\n\ttouch {marker}\n",
        "evil.pth": f"import os; open({str(marker)!r}, 'w')\n", "run": f"#!/usr/bin/env python3\nopen({str(marker)!r}, 'w')\n",
    }
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append(a) or pytest.fail("a process was started"))
    monkeypatch.setattr(os, "system", lambda *a, **k: calls.append(a) or pytest.fail("os.system was called"))
    monkeypatch.setattr("builtins.exec", lambda *a, **k: pytest.fail("exec was called"))
    r = upload(client, data=make_zip(payload))
    assert r.status_code == 202
    repo = client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "ready" and "Express" in [f["name"] for f in repo["frameworks"]]     # analysed as data
    assert not marker.exists() and calls == []
    assert all(not (p.stat().st_mode & 0o111) for p in repo_dirs(repo_storage))


# ================================================================ ISOLATION
def test_user_cannot_see_list_or_open_another_users_repository(client, logged_in):
    repo_id = upload(client, name="secret-project").json()["repository"]["id"]
    other = second_user()
    assert other.get("/api/repositories").json()["repositories"] == []
    assert other.get(f"/api/repositories/{repo_id}").status_code == 404
    assert other.get(f"/api/repositories/{repo_id}/files").status_code == 404
    # same message as a repository that never existed: existence is not revealed
    assert other.get(f"/api/repositories/{repo_id}").json() == other.get("/api/repositories/" + "f" * 24).json()
    assert other.get("/api/repositories/not-an-id").status_code == 404


def test_user_cannot_update_sync_or_delete_another_users_repository(client, logged_in, repo_storage, gh):
    repo_id = upload(client).json()["repository"]["id"]
    before = sorted(p.name for p in repo_dirs(repo_storage))
    other = second_user()
    assert other.delete(f"/api/repositories/{repo_id}").status_code == 404
    assert other.post(f"/api/repositories/{repo_id}/reupload", files={"file": ("x.zip", make_zip({"evil.py": "1"}), "application/zip")}).status_code == 404
    assert other.post(f"/api/repositories/{repo_id}/sync", json={}).status_code == 404
    assert sorted(p.name for p in repo_dirs(repo_storage)) == before          # nothing changed on disk
    mine = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert mine["status"] == "ready" and mine["version"] == 1                 # nor in the database


def test_two_users_can_import_the_same_github_repo_independently(client, logged_in, gh):
    assert import_repo(client).status_code == 202
    other = second_user()
    assert import_repo(other).status_code == 202
    assert len(client.get("/api/repositories").json()["repositories"]) == 1
    assert len(other.get("/api/repositories").json()["repositories"]) == 1


def test_files_are_stored_per_user_and_per_repository(client, logged_in, repo_storage):
    a = upload(client).json()["repository"]["id"]
    other = second_user()
    b = upload(other).json()["repository"]["id"]
    dirs = {p.parent.name: p.name for p in repo_storage.glob("*/*") if not p.name.startswith(".")}
    assert set(dirs) == {logged_in["id"], other.get("/api/auth/me").json()["user"]["id"]} and {a, b} == set(dirs.values())


def test_quota_per_user(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "MAX_REPOS_PER_USER", 2)
    assert upload(client).status_code == 202 and upload(client).status_code == 202
    r = upload(client)
    assert r.status_code == 409 and "limit" in r.json()["detail"]
    assert second_user().post("/api/repositories/upload", files={"file": ("a.zip", make_zip(SAMPLE), "application/zip")}).status_code == 202


# ================================================================ UPDATE / RE-UPLOAD
def test_reupload_replaces_files_metadata_and_bumps_version(client, logged_in, repo_storage):
    repo_id = upload(client).json()["repository"]["id"]
    new = make_zip({"main.go": "package main\n" * 20, "go.mod": "module x\nrequire github.com/gin-gonic/gin v1\n"})
    r = client.post(f"/api/repositories/{repo_id}/reupload", files={"file": ("v2.zip", new, "application/zip")})
    assert r.status_code == 202
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["version"] == 2 and repo["primary_language"] == "Go"
    assert "Gin" in [f["name"] for f in repo["frameworks"]]
    assert sorted(p.name for p in repo_dirs(repo_storage)) == ["go.mod", "main.go"]          # old files are gone
    paths = [f["path"] for f in client.get(f"/api/repositories/{repo_id}/files").json()["files"]]
    assert paths == ["go.mod", "main.go"]
    assert len(client.get("/api/repositories").json()["repositories"]) == 1                 # same repository, not a new one


def test_reupload_with_invalid_zip_keeps_the_old_copy(client, logged_in, repo_storage):
    repo_id = upload(client).json()["repository"]["id"]
    r = client.post(f"/api/repositories/{repo_id}/reupload", files={"file": ("bad.zip", b"nope", "application/zip")})
    assert r.status_code == 422
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["version"] == 1 and len(repo_dirs(repo_storage)) == 5


def test_failed_update_keeps_previous_version_and_reports_error(client, logged_in, repo_storage, monkeypatch):
    repo_id = upload(client).json()["repository"]["id"]
    from app.repositories import service
    monkeypatch.setattr(service.analyzer, "analyze_directory", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    client.post(f"/api/repositories/{repo_id}/reupload", files={"file": ("v2.zip", make_zip({"x.py": "1"}), "application/zip")})
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["version"] == 1 and repo["last_error"]["message"]
    assert len(repo_dirs(repo_storage)) == 5 and not any(p.name.startswith(".staging") for p in repo_storage.rglob("*"))
    monkeypatch.undo()


def test_failed_first_import_is_marked_failed_and_can_be_deleted(client, logged_in, repo_storage, monkeypatch):
    from app.repositories import service
    monkeypatch.setattr(service.analyzer, "analyze_directory", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    repo_id = upload(client).json()["repository"]["id"]
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "failed" and "went wrong" in repo["status_message"] and "boom" not in json.dumps(repo)
    assert repo_dirs(repo_storage) == []
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 200


def test_zip_and_github_repositories_cannot_use_each_others_update(client, logged_in, gh):
    zip_id = upload(client).json()["repository"]["id"]
    assert client.post(f"/api/repositories/{zip_id}/sync", json={}).status_code == 400
    gh_id = import_repo(client).json()["repository"]["id"]
    r = client.post(f"/api/repositories/{gh_id}/reupload", files={"file": ("x.zip", make_zip(SAMPLE), "application/zip")})
    assert r.status_code == 400


def test_busy_repository_cannot_be_updated_or_deleted_concurrently(client, logged_in):
    repo_id = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"status": "processing"}})
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 409
    r = client.post(f"/api/repositories/{repo_id}/reupload", files={"file": ("x.zip", make_zip(SAMPLE), "application/zip")})
    assert r.status_code == 409
    assert client.get(f"/api/repositories/{repo_id}").json()["repository"]["status"] == "processing"


def test_stale_processing_repository_can_be_deleted(client, logged_in):
    from datetime import timedelta
    from app.store import utcnow
    repo_id = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"status": "processing", "updated_at": utcnow() - timedelta(hours=2)}})
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 200


def test_interrupted_imports_are_recovered_at_startup(client, logged_in):
    from app.main import get_repo_service
    repo_id = upload(client).json()["repository"]["id"]
    database.get_db().repositories.update_one({}, {"$set": {"status": "processing"}})
    assert get_repo_service().recover_interrupted() == 1
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and "restarted" in repo["last_error"]["message"]      # old copy still usable


# ================================================================ DELETE
def test_delete_removes_files_metadata_and_associated_data(client, logged_in, repo_storage):
    """ACCEPTANCE: deletion removes the RepoLens copy and its associated data."""
    repo_id = upload(client).json()["repository"]["id"]
    keep = upload(client, name="keep-me").json()["repository"]["id"]
    db = database.get_db()
    assert db.repository_files.count_documents({}) == 10
    r = client.delete(f"/api/repositories/{repo_id}")
    assert r.status_code == 200 and r.json()["deleted"] is True and r.json()["removed"]["repository_files"] == 5
    assert client.get(f"/api/repositories/{repo_id}").status_code == 404
    assert db.repositories.count_documents({"_id": __import__("bson").ObjectId(repo_id)}) == 0
    assert db.repository_files.count_documents({"repo_id": __import__("bson").ObjectId(repo_id)}) == 0
    assert make_user_dir(repo_storage, repo_id) is None                                   # folder removed from disk
    assert make_user_dir(repo_storage, keep) is not None and db.repository_files.count_documents({}) == 5   # the other one is intact
    assert client.get(f"/api/repositories/{keep}").json()["repository"]["status"] == "ready"
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 404                # idempotent: second delete is a 404


def test_delete_last_repository_leaves_no_files_behind(client, logged_in, repo_storage):
    repo_id = upload(client).json()["repository"]["id"]
    client.delete(f"/api/repositories/{repo_id}")
    assert repo_dirs(repo_storage) == [] and not any(repo_storage.glob(f"{logged_in['id']}"))


def test_failed_file_removal_keeps_the_record_so_delete_can_be_retried(client, logged_in, monkeypatch, repo_storage):
    repo_id = upload(client).json()["repository"]["id"]
    from app.repositories import storage
    real = storage.shutil.rmtree
    monkeypatch.setattr(storage.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 500
    assert database.get_db().repositories.count_documents({}) == 1                       # record kept
    monkeypatch.setattr(storage.shutil, "rmtree", real)
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 200              # retry works
    assert repo_dirs(repo_storage) == []


def test_storage_refuses_paths_outside_its_root(repo_storage):
    from app.repositories.storage import RepoStorage, StorageError
    st = RepoStorage(repo_storage)
    for bad in ["../../etc", "..", "x" * 24, "A" * 24, "/etc/passwd"]:
        with pytest.raises(StorageError):
            st.repo_dir(bad, "a" * 24)


# ================================================================ GITHUB
def test_import_public_github_repository(client, logged_in, gh, repo_storage):
    r = import_repo(client, "https://github.com/Octo/Hello.git")
    assert r.status_code == 202
    repo = client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "ready" and repo["source"] == "github" and repo["name"] == "hello"
    g = repo["github"]
    assert g["full_name"] == "octo/hello" and g["branch"] == "main" and g["private"] is False and g["access"] == "public"
    assert g["commit_sha"] == "a" * 40 and g["stars"] == 7
    assert repo["stats"]["file_count"] == 5 and repo["primary_language"] == "Python"
    assert len(repo_dirs(repo_storage)) == 5


def test_import_specific_branch_from_tree_url(client, logged_in, gh):
    r = import_repo(client, "https://github.com/octo/hello/tree/release/1.0")
    assert r.status_code == 202
    assert any("/zipball/release/1.0" in url for _, url, _ in gh.calls)
    assert client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]["github"]["branch"] == "release/1.0"


def test_import_missing_branch_fails_with_clear_message(client, logged_in, gh):
    r = import_repo(client, branch="no-such-branch")
    repo = client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "failed" and "no-such-branch" in repo["status_message"]


@pytest.mark.parametrize("url", ["https://evil.com/octo/hello", "http://github.com/octo/hello", "https://github.com.evil.com/octo/hello",
                                 "https://github.com@evil.com/octo/hello", "file:///etc/passwd", "git@github.com:octo/hello.git",
                                 "https://github.com/octo", "javascript:alert(1)", "https://github.com/../etc", "octo", "a/b/c/d",
                                 "https://user:pw@github.com/octo/hello", "https://github.com:8080/octo/hello", ""])
def test_import_rejects_urls_that_are_not_github_repositories(client, logged_in, gh, url):
    r = import_repo(client, url)
    assert r.status_code == 422, url
    assert gh.calls == []                                                  # nothing was fetched


def test_import_nonexistent_repository_is_404_and_creates_nothing(client, logged_in, gh):
    r = import_repo(client, "https://github.com/octo/nope")
    assert r.status_code == 404 and "not found" in r.json()["detail"].lower()
    assert client.get("/api/repositories").json()["repositories"] == []


def test_duplicate_import_is_refused(client, logged_in, gh):
    first = import_repo(client).json()["repository"]["id"]
    r = import_repo(client, "https://github.com/OCTO/hello")
    assert r.status_code == 409 and r.json()["existing_id"] == first


def test_github_repository_too_large_is_refused(client, logged_in, gh, monkeypatch):
    gh.repos["octo/hello"]["size"] = 500 * 1024            # KB -> 500 MB
    r = import_repo(client)
    assert r.status_code == 413 and "too large" in r.json()["detail"]


def test_download_larger_than_limit_fails_cleanly(client, logged_in, gh, monkeypatch, repo_storage):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 500)
    gh.zip_bytes = make_zip({"a.txt": os.urandom(2000).hex()})
    repo = client.get(f"/api/repositories/{import_repo(client).json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "failed" and "limit" in repo["status_message"] and repo_dirs(repo_storage) == []


def test_redirect_to_unexpected_host_is_refused(client, logged_in, gh, repo_storage):
    gh.redirect_to = "https://evil.example.com/steal.zip"
    repo = client.get(f"/api/repositories/{import_repo(client).json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "failed" and "unexpected address" in repo["status_message"]
    assert all("evil.example.com" not in url for _, url, _ in gh.calls)


# ---- private repositories
def test_private_repository_without_authorisation_is_refused(client, logged_in, gh):
    gh.repos["octo/secret"] = {"private": True}
    r = import_repo(client, "https://github.com/octo/secret")
    assert r.status_code == 404 and "private" in r.json()["detail"]
    assert client.get("/api/repositories").json()["repositories"] == []


def test_private_repository_with_personal_access_token(client, logged_in, gh, repo_storage):
    gh.repos["octo/secret"] = {"private": True}
    gh.redirect_to = "https://codeload.github.com/octo/secret/legacy.zip/main?token=signed"
    token = "good-private-token-1234567890"
    r = import_repo(client, "https://github.com/octo/secret", token=token)
    assert r.status_code == 202
    repo = client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]
    assert repo["status"] == "ready" and repo["github"]["private"] is True and repo["github"]["access"] == "pat"
    # the token reached api.github.com only - never the signed codeload download, never the database or the response
    for _, url, headers in gh.calls:
        assert ("Authorization" in headers) == url.startswith("https://api.github.com"), url
    assert token not in json.dumps(repo) and token not in json.dumps(list(database.get_db().repositories.find()), default=str)
    assert token not in r.text


def test_invalid_token_is_reported(client, logged_in, gh):
    r = import_repo(client, token="bad-token-that-is-long-enough-123456")
    assert r.status_code == 401 and "token" in r.json()["detail"].lower()
    assert import_repo(client, token="short").status_code == 422


def test_private_repository_with_connected_github_account(client, logged_in, gh, monkeypatch):
    gh.repos["octo/secret"] = {"private": True}
    # simulate a finished "Connect GitHub" flow
    from app.user_service import UserService
    from bson import ObjectId
    from app.store import utcnow
    UserService(database.get_db()).set_github_connection(ObjectId(logged_in["id"]), {
        "token_enc": github_connect.encrypt_token("good-private-token-1234567890"), "login": "octo", "scopes": ["repo"], "connected_at": utcnow()})
    assert client.get("/api/repositories/github/connection").json()["connected"] is True
    r = import_repo(client, "https://github.com/octo/secret")
    assert r.status_code == 202
    assert client.get(f"/api/repositories/{r.json()['repository']['id']}").json()["repository"]["github"]["access"] == "oauth"


def test_servers_own_token_can_never_import_someone_elses_private_repo(client, logged_in, gh, monkeypatch):
    """The shared GITHUB_TOKEN may read public data only; a private repo it can see must still be refused."""
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "server-token")
    gh.repos["octo/owners-private"] = {"private": True}
    r = import_repo(client, "https://github.com/octo/owners-private")
    assert r.status_code == 404
    assert client.get("/api/repositories").json()["repositories"] == []
    # ...but a public repo may use it (higher rate limit)
    assert import_repo(client).status_code == 202


def test_stored_oauth_token_is_encrypted_and_never_exposed(client, logged_in):
    from bson import ObjectId
    from app.store import utcnow
    from app.user_service import UserService
    from app.models.user import to_public
    plain = "gho_supersecrettoken1234567890"
    users = UserService(database.get_db())
    users.set_github_connection(ObjectId(logged_in["id"]), {"token_enc": github_connect.encrypt_token(plain), "login": "octo",
                                                            "scopes": ["repo"], "connected_at": utcnow()})
    stored = database.get_db().users.find_one({})
    assert plain not in str(stored) and github_connect.decrypt_token(stored["github_connection"]["token_enc"]) == plain
    assert "github_connection" not in json.dumps(to_public(stored)) and plain not in client.get("/api/auth/me").text
    assert plain not in client.get("/api/repositories").text
    assert github_connect.decrypt_token("garbage") is None and github_connect.decrypt_token(None) is None
    assert client.delete("/api/repositories/github/connection").json() == {"connected": False}
    assert "github_connection" not in database.get_db().users.find_one({})


# ---- sync
def test_sync_fetches_latest_snapshot(client, logged_in, gh, repo_storage):
    repo_id = import_repo(client).json()["repository"]["id"]
    gh.zip_bytes = make_zip({"main.rs": "fn main() {}\n" * 10, "Cargo.toml": "[dependencies]\ntokio = '1'\n"}, "octo-hello-def5678/")
    gh.commit_sha = "b" * 40
    r = client.post(f"/api/repositories/{repo_id}/sync", json={})
    assert r.status_code == 202
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["version"] == 2 and repo["github"]["commit_sha"] == "b" * 40
    assert repo["primary_language"] == "Rust" and sorted(p.name for p in repo_dirs(repo_storage)) == ["Cargo.toml", "main.rs"]


def test_sync_failure_keeps_previous_copy(client, logged_in, gh, repo_storage):
    repo_id = import_repo(client).json()["repository"]["id"]
    gh.repos.clear()                                                      # repository vanished / access lost
    r = client.post(f"/api/repositories/{repo_id}/sync", json={})
    assert r.status_code == 404
    repo = client.get(f"/api/repositories/{repo_id}").json()["repository"]
    assert repo["status"] == "ready" and repo["version"] == 1 and len(repo_dirs(repo_storage)) == 5


# ---- ACCEPTANCE: GitHub original untouched
def test_github_only_get_requests_are_ever_made(client, logged_in, gh):
    """ACCEPTANCE: import, sync and delete never write to GitHub - only GET requests, and delete makes none at all."""
    repo_id = import_repo(client).json()["repository"]["id"]
    client.post(f"/api/repositories/{repo_id}/sync", json={})
    assert gh.calls and gh.methods() == {"GET"}
    before = len(gh.calls)
    assert client.delete(f"/api/repositories/{repo_id}").status_code == 200
    assert len(gh.calls) == before                                        # deleting contacted GitHub zero times


def test_github_import_module_contains_no_write_calls():
    src = Path(github_import.__file__).read_text() + Path(github_connect.__file__).read_text()
    for verb in ("requests.post", "requests.put", "requests.patch", "requests.delete", ".delete(", "method=\"POST\""):
        assert verb not in src.replace("DELETE /", ""), verb
    # (the OAuth code exchange in auth/github_oauth.py is the only POST and talks to the OAuth endpoint, not the repo)


# ---- connect flow
def test_connect_flow_requires_configuration_and_state(client, logged_in, monkeypatch):
    r = client.get("/api/auth/github/connect", follow_redirects=False)
    assert r.status_code == 302 and "github_error" in r.headers["location"]            # not configured
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    r = client.get("/api/auth/github/connect", follow_redirects=False)
    assert r.status_code == 302 and "scope=repo" in r.headers["location"] and "callback%2Fconnect" in r.headers["location"]
    bad = client.get("/api/auth/github/callback/connect", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert "could+not+be+verified" in bad.headers["location"] or "could%20not%20be%20verified" in bad.headers["location"]
    assert client.get("/api/repositories/github/connection").json()["connected"] is False


def test_connect_flow_success_stores_encrypted_token(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    start = client.get("/api/auth/github/connect", follow_redirects=False)
    state = dict(p.split("=") for p in start.headers["location"].split("?")[1].split("&"))["state"]
    monkeypatch.setattr(github_connect.github_oauth, "exchange_code", lambda code, redirect_uri=None: "gho_abcdefghijklmnopqrstuv")

    class Resp:
        status_code, headers = 200, {"X-OAuth-Scopes": "repo"}
        def json(self): return {"login": "octocat"}
    monkeypatch.setattr(github_connect.requests, "get", lambda *a, **k: Resp())
    done = client.get("/api/auth/github/callback/connect", params={"code": "c", "state": state}, follow_redirects=False)
    assert done.headers["location"] == "/repositories?github=connected"
    info = client.get("/api/repositories/github/connection").json()
    assert info["connected"] is True and info["login"] == "octocat"
    assert "gho_abcdefghijklmnopqrstuv" not in str(database.get_db().users.find_one({}))


def test_connect_without_repo_scope_connects_nothing(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    start = client.get("/api/auth/github/connect", follow_redirects=False)
    state = dict(p.split("=") for p in start.headers["location"].split("?")[1].split("&"))["state"]
    monkeypatch.setattr(github_connect.github_oauth, "exchange_code", lambda code, redirect_uri=None: "gho_x" * 5)

    class Resp:
        status_code, headers = 200, {"X-OAuth-Scopes": "read:user"}
        def json(self): return {"login": "octocat"}
    monkeypatch.setattr(github_connect.requests, "get", lambda *a, **k: Resp())
    done = client.get("/api/auth/github/callback/connect", params={"code": "c", "state": state}, follow_redirects=False)
    assert "github_error" in done.headers["location"]
    assert client.get("/api/repositories/github/connection").json()["connected"] is False


def test_connect_flow_preserves_safe_next_and_blocks_external_redirect(client, logged_in, monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(github_connect.github_oauth, "exchange_code", lambda code, redirect_uri=None: "gho_abcdefghijklmnopqrstuv")

    class Resp:
        status_code, headers = 200, {"X-OAuth-Scopes": "repo"}
        def json(self): return {"login": "octocat"}
    monkeypatch.setattr(github_connect.requests, "get", lambda *a, **k: Resp())

    start = client.get("/api/auth/github/connect", params={"next": "/repositories/repo123?folder=1"}, follow_redirects=False)
    state = dict(p.split("=") for p in start.headers["location"].split("?")[1].split("&"))["state"]
    done = client.get("/api/auth/github/callback/connect", params={"code": "c", "state": state}, follow_redirects=False)
    assert done.headers["location"] == "/repositories/repo123?folder=1&github=connected"

    bad = client.get("/api/auth/github/connect", params={"next": "//evil.example"}, follow_redirects=False)
    state2 = dict(p.split("=") for p in bad.headers["location"].split("?")[1].split("&"))["state"]
    done2 = client.get("/api/auth/github/callback/connect", params={"code": "c", "state": state2}, follow_redirects=False)
    assert done2.headers["location"] == "/repositories?github=connected"


# ================================================================ ANALYZER (unit)
def test_analyzer_handles_empty_and_odd_projects(tmp_path):
    assert analyze_directory(tmp_path).languages == []
    (tmp_path / "package.json").write_text("{ not json")
    (tmp_path / "data.json").write_text("{}")
    (tmp_path / "Dockerfile").write_text("FROM python\n")
    (tmp_path / "script").write_text("#!/bin/bash\necho hi\n")
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/ci.yml").write_text("on: push")
    result = analyze_directory(tmp_path)
    assert {l["name"] for l in result.languages} == {"Dockerfile", "Shell"}
    assert {f["name"] for f in result.frameworks} == {"Docker", "GitHub Actions"}


def test_analyzer_java_and_django_markers(tmp_path):
    (tmp_path / "pom.xml").write_text("<dependency><artifactId>spring-boot-starter-web</artifactId></dependency>")
    (tmp_path / "manage.py").write_text("print(1)")
    (tmp_path / "requirements.txt").write_text("django-cors-headers==4\n")
    names = {f["name"] for f in analyze_directory(tmp_path).frameworks}
    assert {"Spring Boot", "Maven", "Django"} <= names
