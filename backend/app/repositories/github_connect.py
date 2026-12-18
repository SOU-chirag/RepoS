"""Authorised access to PRIVATE repositories.

Two ways for a user to give RepoLens access to their own private repositories:

1. "Connect GitHub" (OAuth, recommended for convenience): a second authorisation with the `repo` scope. The access token
   is stored ENCRYPTED (Fernet/AES) on the user's document and is used only to read the repositories the user imports.
   Note: GitHub OAuth Apps can only ask for the broad `repo` scope; RepoLens itself only ever issues GET requests.
2. A personal access token pasted into the import form (a fine-grained, read-only "Contents: Read" token is the safest
   choice). It is used for that one import only and is not stored.

This module holds the encryption helpers and the OAuth endpoints for option 1.
"""
import logging
import secrets
from typing import Optional
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..auth import github_oauth
from ..auth.github_oauth import GitHubOAuthError
from ..auth.security import get_current_user, get_user_service
from ..config import settings
from ..store import utcnow
from ..token_crypto import decrypt_token, encrypt_token  # noqa: F401  (re-exported)
from ..user_service import UserService

log = logging.getLogger("repolens.repos")
router = APIRouter(tags=["repositories"])

CONNECT_STATE_COOKIE = "repolens_connect_state"
CONNECT_NEXT_COOKIE = "repolens_connect_next"
CONNECT_COOKIE_PATH = "/"
CONNECT_SCOPE = "repo"


# token encryption lives in app/token_crypto.py (also used by the GitHub sign-in); re-exported here
def user_token(user: dict) -> Optional[str]:
    connection = user.get("github_connection") or {}
    return decrypt_token(connection.get("token_enc"))


def connection_summary(user: dict) -> dict:
    connection = user.get("github_connection") or {}
    token_ok = bool(user_token(user))
    status = (connection.get("status") or "connected") if token_ok else "disconnected"
    connected = token_ok and status == "connected"
    return {
        "oauth_available": settings.github_oauth_enabled,
        "connected": connected,
        "status": status,
        "status_message": connection.get("status_message") if token_ok else None,
        "login": connection.get("login") if token_ok else None,
        "scopes": connection.get("scopes", []) if token_ok else [],
        "connected_at": connection["connected_at"].isoformat() + "Z" if token_ok and connection.get("connected_at") else None,
        # the dashboard explains this honestly: GitHub OAuth apps cannot request a read-only private scope
        "scope": CONNECT_SCOPE,
    }


# ---------------------------------------------------------------- OAuth endpoints
def _safe_next(raw: str) -> str:
    """Only allow relative same-origin paths back into RepoLens."""
    if isinstance(raw, str) and raw.startswith("/") and not raw.startswith(("//", "/\\")) and "\r" not in raw and "\n" not in raw:
        return raw
    return "/repositories"


def _with_query(url: str, key: str, value: str) -> str:
    parts = urlsplit(url)
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in ("github", "github_error")]
    params.append((key, value))
    return urlunsplit(("", "", parts.path, urlencode(params), ""))


def _redirect_error(message: str, next_url: str = "/repositories") -> RedirectResponse:
    response = RedirectResponse(_with_query(_safe_next(next_url), "github_error", message), status_code=302)
    response.delete_cookie(CONNECT_STATE_COOKIE, path=CONNECT_COOKIE_PATH)
    response.delete_cookie(CONNECT_NEXT_COOKIE, path=CONNECT_COOKIE_PATH)
    return response


@router.get("/api/auth/github/connect")
def github_connect(request: Request, next: str = "/repositories", users: UserService = Depends(get_user_service)):
    """Browser navigation: send the logged-in user to GitHub to authorise private-repository access."""
    target_next = _safe_next(next)
    if not settings.github_oauth_enabled:
        return _redirect_error("GitHub is not configured on this server. Ask the administrator, or use a personal access token.", target_next)
    try:
        get_current_user(request, users)
    except HTTPException:
        return RedirectResponse(f"/login?next={quote(target_next)}", status_code=302)
    state = github_oauth.new_state()
    query = {"client_id": settings.GITHUB_CLIENT_ID, "redirect_uri": settings.GITHUB_CONNECT_REDIRECT_URI,
             "scope": CONNECT_SCOPE, "state": state}
    response = RedirectResponse(f"{github_oauth.AUTHORIZE_URL}?{urlencode(query)}", status_code=302)
    response.set_cookie(CONNECT_STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                        secure=settings.COOKIE_SECURE, path=CONNECT_COOKIE_PATH)
    response.set_cookie(CONNECT_NEXT_COOKIE, target_next, max_age=600, httponly=True, samesite="lax",
                        secure=settings.COOKIE_SECURE, path=CONNECT_COOKIE_PATH)
    return response


@router.get("/api/auth/github/callback/connect")
def github_connect_callback(request: Request, code: str = "", state: str = "", error: str = "",
                            users: UserService = Depends(get_user_service)):
    target_next = _safe_next(request.cookies.get(CONNECT_NEXT_COOKIE, ""))
    if not settings.github_oauth_enabled:
        return _redirect_error("GitHub is not configured on this server.", target_next)
    try:
        user = get_current_user(request, users)                 # the user must still be logged in to RepoLens
    except HTTPException:
        return RedirectResponse(f"/login?next={quote(target_next)}", status_code=302)
    if error:
        return _redirect_error("GitHub access was not granted.", target_next)
    expected = request.cookies.get(CONNECT_STATE_COOKIE, "")
    if not code or not state or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
        return _redirect_error("The GitHub connection could not be verified. Please try again.", target_next)
    try:
        token = github_oauth.exchange_code(code, redirect_uri=settings.GITHUB_CONNECT_REDIRECT_URI)
        resp = requests.get(github_oauth.API_USER, timeout=github_oauth.TIMEOUT,
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        if resp.status_code != 200:
            raise GitHubOAuthError("GitHub refused to confirm the connection.")
        login = resp.json().get("login")
        scopes = [s.strip() for s in resp.headers.get("X-OAuth-Scopes", "").split(",") if s.strip()]
    except (GitHubOAuthError, requests.RequestException, ValueError) as exc:
        log.warning("GitHub connect failed: %s", exc)
        return _redirect_error("Connecting to GitHub failed. Please try again.", target_next)
    if "repo" not in scopes:
        return _redirect_error("Private repository access was not granted, so nothing was connected.", target_next)
    users.set_github_connection(user["_id"], {"token_enc": encrypt_token(token), "login": login,
                                               "scopes": scopes, "connected_at": utcnow()})
    response = RedirectResponse(_with_query(target_next, "github", "connected"), status_code=302)
    response.delete_cookie(CONNECT_STATE_COOKIE, path=CONNECT_COOKIE_PATH)
    response.delete_cookie(CONNECT_NEXT_COOKIE, path=CONNECT_COOKIE_PATH)
    return response


router.add_api_route("/auth/github/callback/connect", github_connect_callback, methods=["GET"], include_in_schema=False)
