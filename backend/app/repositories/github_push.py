"""Push the RepoLens copy of a project to the USER'S OWN GitHub repository.

This is the ONLY module that writes to GitHub, and it only runs when the user presses "Push to GitHub" and confirms.
Import, sync and delete (github_import.py / service.py) stay strictly read-only.

HOW: GitHub's Git Data REST API - no `git` binary, no checkout, no hooks, nothing from the project is ever run.
  1. read the target branch and its file tree,
  2. upload only the files that are new or different (blobs are compared by their git SHA-1),
  3. create one tree + one commit on top of the branch head,
  4. move a branch to that commit (a NEW branch by default; the existing branch only if the user chose so).
History is never rewritten: the branch update is a normal fast-forward (`force: false`).

SAFETY
* The token is the user's own (the account they signed in with, or one they pasted). It is only sent to api.github.com.
* Write permission on the target is checked first (`permissions.push`).
* Files that usually hold secrets (.env, private keys ...) are never uploaded.
* Files that exist on GitHub but not in the RepoLens copy are kept unless the user ticked "delete removed files".
"""
import base64
import hashlib
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import requests

from ..auth.github_oauth import format_rate_limit_reset
from ..config import settings
from .github_import import BRANCH_RE, REPO_RE, GitHubImportError

API = "https://api.github.com"
SECRET_NAMES = re.compile(r"(^|/)(\.env(\.(?!example$|sample$|template$|dist$)[^/]+)?|id_rsa|id_dsa|id_ecdsa|id_ed25519|"
                          r"[^/]+\.(pem|key|p12|pfx|jks|keystore|ppk)|\.netrc|\.npmrc|\.pypirc|credentials\.json|"
                          r"service[-_]?account[^/]*\.json)$", re.I)
MAX_PUSH_SECONDS = 300


class PushError(GitHubImportError):
    """A problem while pushing (status code attached). Subclass keeps the shared error handler working."""


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def is_secret_path(path: str) -> bool:
    return bool(SECRET_NAMES.search(path))


def auto_branch_name() -> str:
    return "repolens/update-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


class GitHubPusher:
    def __init__(self, token: str):
        if not token:
            raise PushError("Connect your GitHub account (sign in with GitHub) or provide a token before pushing.", 400)
        self.token = token
        self._deadline = time.monotonic() + MAX_PUSH_SECONDS

    # ---------- plumbing ----------
    def _call(self, method: str, path: str, **kwargs):
        if time.monotonic() > self._deadline:
            raise PushError("The push took too long and was stopped. Nothing is half-written: no branch was moved.", 504)
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "RepoLens-MCA-Project",
                   "X-GitHub-Api-Version": "2022-11-28", "Authorization": f"Bearer {self.token}"}
        fn = {"GET": requests.get, "POST": requests.post, "PATCH": requests.patch}[method]
        try:
            return fn(API + path, headers=headers, timeout=(10, 60), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise PushError("Could not reach GitHub. Check the connection and try again.", 502)

    @staticmethod
    def _fail(resp, what: str) -> None:
        code = resp.status_code
        message = ""
        try:
            message = (resp.json() or {}).get("message", "")
        except ValueError:
            pass
        if code == 401:
            raise PushError("GitHub rejected the access token. Sign in with GitHub again or use a new token.", 401)
        if code in (403, 429):
            if resp.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in message.lower():
                wait = format_rate_limit_reset(resp.headers)
                raise PushError(f"GitHub rate limit reached{wait}. Please try again later.", 429)
            raise PushError(f"GitHub did not allow {what}. Your token needs write access to this repository "
                            "(organisation repositories can require SSO authorisation or restrict OAuth apps).", 403)
        if code == 404:
            raise PushError(f"GitHub could not find {what}, or your account has no write access to it.", 404)
        if code == 409:
            raise PushError(f"GitHub reported a conflict while {what}"
                            + (" - the repository is empty; create the first commit on GitHub, or let RepoLens create a new repository." if "empty" in message.lower() else "."), 409)
        if code == 422:
            raise PushError(f"GitHub refused {what}: {message or 'the data was not accepted'}.", 422)
        if code >= 500:
            raise PushError("GitHub is having problems right now. Please try again later.", 502)
        raise PushError(f"GitHub answered unexpectedly ({code}) while {what}.", 502)

    def _ok(self, method, path, what, expect=(200, 201), **kwargs) -> dict:
        resp = self._call(method, path, **kwargs)
        if resp.status_code not in expect:
            self._fail(resp, what)
        try:
            return resp.json()
        except ValueError:
            raise PushError("GitHub sent an unreadable answer.", 502)

    # ---------- repository ----------
    def get_repo(self, owner: str, repo: str) -> dict:
        data = self._ok("GET", f"/repos/{quote(owner)}/{quote(repo)}", "to read the target repository", (200,))
        if not (data.get("permissions") or {}).get("push"):
            raise PushError("Your GitHub account cannot write to this repository, so RepoLens will not push to it.", 403)
        if data.get("archived"):
            raise PushError("This repository is archived on GitHub (read-only).", 409)
        return data

    def create_repo(self, name: str, private: bool, description: str = "") -> dict:
        if not REPO_RE.match(name or "") or name in (".", ".."):
            raise PushError("That is not a valid GitHub repository name.", 422)
        # auto_init makes the first commit (a README) because the Git Data API cannot write to a completely empty repo
        return self._ok("POST", "/user/repos", "to create the repository",
                        json={"name": name, "private": bool(private), "description": (description or "")[:300], "auto_init": True})

    # ---------- the push ----------
    def push(self, owner: str, repo: str, local_dir: Path, *, base_branch: str, new_branch: Optional[str],
             message: str, delete_removed: bool = False) -> dict:
        base = quote(base_branch, safe="/")
        ref = self._call("GET", f"/repos/{quote(owner)}/{quote(repo)}/git/ref/heads/{base}")
        if ref.status_code == 404:
            raise PushError(f"The branch \"{base_branch}\" does not exist in {owner}/{repo}.", 404)
        if ref.status_code == 409:
            self._fail(ref, "reading the branch")
        if ref.status_code != 200:
            self._fail(ref, "reading the branch")
        head_sha = ref.json()["object"]["sha"]
        head = self._ok("GET", f"/repos/{quote(owner)}/{quote(repo)}/git/commits/{head_sha}", "to read the latest commit", (200,))
        base_tree = head["tree"]["sha"]
        tree = self._ok("GET", f"/repos/{quote(owner)}/{quote(repo)}/git/trees/{base_tree}?recursive=1", "to read the file list", (200,))
        if tree.get("truncated"):
            raise PushError("This repository is too large to compare file by file through the API. Push is not available for it.", 413)
        remote = {e["path"]: e for e in tree.get("tree", []) if e.get("type") == "blob"}

        # ---- compare the local copy with GitHub
        local, excluded = {}, []
        for current, dirs, names in os.walk(local_dir, followlinks=False):
            for name in names:
                path = Path(current) / name
                if path.is_symlink() or not path.is_file():
                    continue
                rel = path.relative_to(local_dir).as_posix()
                if is_secret_path(rel):
                    excluded.append(rel)
                    continue
                local[rel] = path
        changed = []
        for rel, path in sorted(local.items()):
            data = path.read_bytes()
            sha = git_blob_sha(data)
            if rel not in remote or remote[rel]["sha"] != sha:
                changed.append((rel, data, sha))
        removed = sorted(p for p in remote if p not in local and not is_secret_path(p)) if delete_removed else []
        if not changed and not removed:
            return {"changed": 0, "deleted": 0, "excluded": sorted(excluded), "commit_sha": None, "branch": None, "url": None,
                    "nothing_to_push": True}
        if len(changed) + len(removed) > settings.MAX_PUSH_FILES:
            raise PushError(f"{len(changed) + len(removed)} files differ, which is more than one push allows "
                            f"({settings.MAX_PUSH_FILES}). Push a smaller project or raise MAX_PUSH_FILES.", 413)

        # ---- upload new/changed files, build the tree
        entries = []
        for rel, data, sha in changed:
            blob = self._ok("POST", f"/repos/{quote(owner)}/{quote(repo)}/git/blobs", f"to upload {rel}",
                            json={"content": base64.b64encode(data).decode(), "encoding": "base64"})
            sha = blob["sha"]
            entries.append({"path": rel, "mode": remote.get(rel, {}).get("mode", "100644"), "type": "blob", "sha": sha})
        for rel in removed:
            entries.append({"path": rel, "mode": remote[rel].get("mode", "100644"), "type": "blob", "sha": None})
        new_tree = self._ok("POST", f"/repos/{quote(owner)}/{quote(repo)}/git/trees", "to create the new file tree",
                            json={"base_tree": base_tree, "tree": entries})
        commit = self._ok("POST", f"/repos/{quote(owner)}/{quote(repo)}/git/commits", "to create the commit",
                          json={"message": message, "tree": new_tree["sha"], "parents": [head_sha]})

        # ---- move a branch to the commit
        if new_branch:
            self._ok("POST", f"/repos/{quote(owner)}/{quote(repo)}/git/refs", f"to create the branch {new_branch}",
                     json={"ref": f"refs/heads/{new_branch}", "sha": commit["sha"]})
            target = new_branch
        else:
            self._ok("PATCH", f"/repos/{quote(owner)}/{quote(repo)}/git/refs/heads/{base}", f"to update the branch {base_branch}",
                     (200,), json={"sha": commit["sha"], "force": False})
            target = base_branch
        return {"changed": len(changed), "deleted": len(removed), "excluded": sorted(excluded), "commit_sha": commit["sha"],
                "branch": target, "url": f"https://github.com/{owner}/{repo}/commit/{commit['sha']}",
                "branch_url": f"https://github.com/{owner}/{repo}/tree/{quote(target, safe='/')}", "nothing_to_push": False}


def validate_target_branch(name: Optional[str]) -> Optional[str]:
    if name is None or not str(name).strip():
        return None
    name = str(name).strip()
    if not BRANCH_RE.match(name) or ".." in name or name.startswith(("/", "-")) or name.endswith(("/", ".lock")) or "//" in name:
        raise ValueError("Branch name contains characters that are not allowed")
    return name
