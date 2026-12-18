"""Import a repository from GitHub as a ZIP snapshot.

READ-ONLY BY DESIGN: the only HTTP method used in this module is GET (`requests.get`). RepoLens never pushes, forks,
edits, deletes or changes settings of the GitHub repository - it downloads a copy. Deleting a repository in RepoLens
therefore cannot affect the original either (the delete code path makes no GitHub call at all).

TOKENS
* A token is only sent to api.github.com. The ZIP itself is downloaded from codeload.github.com through the pre-signed
  redirect URL GitHub gives us, and the Authorization header is NOT sent there.
* The server's own GITHUB_TOKEN (used by Sprint 1 for searching public data) is only ever used for PUBLIC
  repositories: if the repository turns out to be private and the user brought no token of their own, the import is
  refused, so one user can never import the server owner's private code.
* Tokens are never stored on a repository document, logged, or returned to the browser.
"""
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlparse

import requests

from ..auth.github_oauth import format_rate_limit_reset
from ..config import settings
from .upload import UploadError

API = "https://api.github.com"
ALLOWED_DOWNLOAD_HOSTS = {"codeload.github.com", "api.github.com"}
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,200}$")
CHUNK = 64 * 1024
NOT_FOUND = ("Repository not found. If it is private, connect your GitHub account (or paste a personal access token "
             "with read access to it) and try again.")


class GitHubImportError(UploadError):
    """Import problem with an HTTP status code attached (subclass of UploadError so callers can treat both alike)."""


@dataclass
class RepoRef:
    owner: str
    repo: str
    branch: Optional[str] = None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


def validate_branch(branch: Optional[str]) -> Optional[str]:
    if branch is None or not str(branch).strip():
        return None
    branch = str(branch).strip()
    if not BRANCH_RE.match(branch) or ".." in branch or branch.startswith("/") or branch.endswith("/"):
        raise ValueError("Branch name contains characters that are not allowed")
    return branch


def parse_github_url(text: str) -> RepoRef:
    """Accept 'owner/repo', 'https://github.com/owner/repo(.git)' and '.../tree/<branch>'. Anything else is refused.

    Only the host github.com is accepted, so this cannot be turned into a request to some other server (SSRF)."""
    text = (text or "").strip()
    if not text or len(text) > 300:
        raise ValueError("Enter a GitHub repository URL such as https://github.com/owner/repo")
    branch = None
    if "://" in text or text.lower().startswith(("github.com/", "www.github.com/")):
        if "://" not in text:
            text = "https://" + text
        parsed = urlparse(text)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ("github.com", "www.github.com"):
            raise ValueError("Only https://github.com/... repositories can be imported")
        if parsed.username or parsed.password or parsed.port:
            raise ValueError("The URL must not contain credentials or a port")
        parts = [p for p in parsed.path.split("/") if p]
    else:
        parts = [p for p in text.split("/") if p]
        if len(parts) != 2:
            raise ValueError("Enter a GitHub repository URL such as https://github.com/owner/repo")
    if len(parts) < 2:
        raise ValueError("The URL must point to a repository: https://github.com/owner/repo")
    owner, repo = parts[0], parts[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if len(parts) >= 4 and parts[2] == "tree":
        branch = "/".join(parts[3:])
    if not OWNER_RE.match(owner) or not REPO_RE.match(repo) or repo in (".", ".."):
        raise ValueError("That does not look like a valid GitHub repository name")
    return RepoRef(owner, repo, validate_branch(branch))


class GitHubImporter:
    """Talks to GitHub for one import. `token` is the user's own token (or None); `server_token` is the shared one."""

    def __init__(self, token: Optional[str] = None, token_source: str = "none"):
        self.token = token or None
        self.token_source = token_source if token else "none"          # none | oauth | pat
        self.server_token = "" if token else settings.GITHUB_TOKEN     # only used if the user has no token
        self._deadline = None

    # ---------- plumbing ----------
    def _auth_headers(self) -> dict:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "RepoLens-MCA-Project",
                   "X-GitHub-Api-Version": "2022-11-28"}
        token = self.token or self.server_token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _api_get(self, path: str, extra_headers: Optional[dict] = None, **kwargs):
        headers = self._auth_headers()
        headers.update(extra_headers or {})
        try:
            return requests.get(API + path, headers=headers, timeout=(10, 30), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise GitHubImportError("Could not reach GitHub. Check the connection and try again.", 502)

    @staticmethod
    def _raise_for(resp) -> None:
        code = resp.status_code
        if code == 404:
            raise GitHubImportError(NOT_FOUND, 404)
        if code == 401:
            raise GitHubImportError("GitHub rejected the access token. Reconnect your GitHub account or use a new token.", 401)
        if code in (403, 429):
            message = ""
            try:
                message = (resp.json() or {}).get("message", "")
            except ValueError:
                pass
            if resp.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in message.lower():
                wait = format_rate_limit_reset(resp.headers)
                raise GitHubImportError(f"GitHub rate limit reached{wait}. Connect your GitHub account or try again later.", 429)
            raise GitHubImportError("GitHub denied access to this repository. Your token may lack permission "
                                    "(organisation repositories can require SSO authorisation).", 403)
        if code >= 500:
            raise GitHubImportError("GitHub is having problems right now. Please try again later.", 502)
        if code != 200:
            raise GitHubImportError(f"GitHub answered with an unexpected status ({code}).", 502)

    # ---------- steps ----------
    def fetch_repo_info(self, ref: RepoRef) -> dict:
        """One GET: metadata + access check. Raises GitHubImportError (404 for 'missing or no access')."""
        resp = self._api_get(f"/repos/{quote(ref.owner)}/{quote(ref.repo)}")
        self._raise_for(resp)
        try:
            data = resp.json()
        except ValueError:
            raise GitHubImportError("GitHub sent an unreadable answer.", 502)
        if data.get("private") and self.token_source == "none":
            # Only the server's shared token (or nothing) could see this - refuse, whoever owns it.
            raise GitHubImportError(NOT_FOUND, 404)
        size_bytes = int(data.get("size") or 0) * 1024
        if size_bytes > settings.MAX_GITHUB_REPO_BYTES:
            raise GitHubImportError(f"This repository is too large to import (GitHub reports about "
                                    f"{size_bytes // (1024 * 1024)} MB, the limit is "
                                    f"{settings.MAX_GITHUB_REPO_BYTES // (1024 * 1024)} MB).", 413)
        full_name = data.get("full_name") or ref.full_name
        owner, _, repo = full_name.partition("/")
        if not OWNER_RE.match(owner or "") or not REPO_RE.match(repo or ""):
            raise GitHubImportError("GitHub sent an unexpected repository name.", 502)
        return {
            "owner": owner, "repo": repo, "full_name": full_name,
            "url": data.get("html_url") or f"https://github.com/{full_name}",
            "private": bool(data.get("private")), "default_branch": data.get("default_branch") or "main",
            "description": (data.get("description") or "")[:500], "stars": int(data.get("stargazers_count") or 0),
            "primary_language": data.get("language"), "archived": bool(data.get("archived")),
            "size_bytes": size_bytes,
        }

    def list_user_repos(self, page: int = 1) -> list:
        """The repositories the token's owner can access (for the 'pick one of my repositories' list). GET only."""
        resp = self._api_get(f"/user/repos?per_page=100&page={int(page)}&sort=updated&affiliation=owner,collaborator,organization_member")
        self._raise_for(resp)
        try:
            rows = resp.json()
        except ValueError:
            raise GitHubImportError("GitHub sent an unreadable answer.", 502)
        return [{"full_name": r.get("full_name"), "private": bool(r.get("private")), "description": (r.get("description") or "")[:200],
                 "default_branch": r.get("default_branch") or "main", "language": r.get("language"), "updated_at": r.get("pushed_at"),
                 "can_push": bool((r.get("permissions") or {}).get("push")), "fork": bool(r.get("fork"))}
                for r in rows if isinstance(r, dict) and r.get("full_name")]

    def resolve_commit(self, owner: str, repo: str, branch: str) -> Optional[str]:
        """Latest commit SHA of the branch (for 'is it up to date?'). Failure is not fatal."""
        try:
            resp = self._api_get(f"/repos/{quote(owner)}/{quote(repo)}/commits/{quote(branch, safe='')}",
                                 {"Accept": "application/vnd.github.sha"})
        except GitHubImportError:
            return None
        if resp.status_code == 200:
            sha = (getattr(resp, "text", "") or "").strip()
            return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None
        return None

    def download_zip(self, owner: str, repo: str, branch: str, destination: Path) -> int:
        """Stream the branch snapshot into `destination`. Enforces the size limit and an overall time limit."""
        self._deadline = time.monotonic() + settings.GITHUB_DOWNLOAD_TIMEOUT
        url = f"{API}/repos/{quote(owner)}/{quote(repo)}/zipball/{quote(branch, safe='/')}"
        headers = self._auth_headers()
        resp = None
        for hop in range(4):                                           # follow at most 3 redirects, by hand
            host = urlparse(url).hostname or ""
            if urlparse(url).scheme != "https" or host not in ALLOWED_DOWNLOAD_HOSTS:
                raise GitHubImportError("GitHub redirected the download to an unexpected address, so it was refused.", 502)
            send = headers if host == "api.github.com" else {"User-Agent": "RepoLens-MCA-Project"}   # no token off api.github.com
            try:
                resp = requests.get(url, headers=send, stream=True, allow_redirects=False, timeout=(10, 30))
            except requests.RequestException:
                raise GitHubImportError("Could not download from GitHub. Please try again.", 502)
            if resp.status_code in (301, 302, 303, 307, 308):
                url = resp.headers.get("Location", "")
                resp.close()
                continue
            break
        else:
            raise GitHubImportError("GitHub redirected too many times.", 502)
        try:
            if resp.status_code == 404:                      # the repository itself was already found, so the ref is wrong
                raise GitHubImportError(f"The branch or tag \"{branch}\" was not found in this repository.", 404)
            self._raise_for(resp)
            written = 0
            with open(destination, "wb") as out:
                for chunk in resp.iter_content(CHUNK):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > settings.MAX_UPLOAD_BYTES:
                        raise GitHubImportError(f"The repository download is larger than the "
                                                f"{settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.", 413)
                    if time.monotonic() > self._deadline:
                        raise GitHubImportError("The download took too long and was stopped.", 504)
                    out.write(chunk)
            return written
        except requests.RequestException:
            raise GitHubImportError("The download from GitHub was interrupted.", 502)
        finally:
            resp.close()
