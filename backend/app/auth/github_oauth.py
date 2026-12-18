"""GitHub OAuth (authorization-code flow). Only talks to GitHub; knows nothing about our users or cookies.

Flow:  /api/auth/github/login  ->  github.com/login/oauth/authorize  ->  /api/auth/github/callback?code&state
Create the OAuth App at GitHub > Settings > Developer settings > OAuth Apps. The callback URL there must equal
GITHUB_REDIRECT_URI. We only request `read:user user:email` (identity + verified e-mail, no repository access).
"""
from datetime import datetime, timezone
import secrets
from urllib.parse import urlencode

import requests

from ..config import settings

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
API_USER = "https://api.github.com/user"
API_EMAILS = "https://api.github.com/user/emails"
API_RATE_LIMIT = "https://api.github.com/rate_limit"
TIMEOUT = 10

OAUTH_ERROR_MESSAGES = {
    "access_denied": "GitHub sign-in was cancelled or permissions were declined.",
    "redirect_uri_mismatch": "GitHub OAuth callback URL mismatch. Check GITHUB_REDIRECT_URI configuration.",
    "bad_verification_code": "The GitHub authorization code expired or was already used. Please try signing in again.",
    "incorrect_client_credentials": "GitHub OAuth app credentials are invalid on this server.",
    "application_suspended": "The GitHub OAuth application is currently suspended.",
}


class GitHubOAuthError(Exception):
    """Anything that goes wrong while talking to GitHub during sign-in."""


def friendly_oauth_error(error: str, description: str = "") -> str:
    code = (error or "").strip().lower()
    if code in OAUTH_ERROR_MESSAGES:
        return OAUTH_ERROR_MESSAGES[code]
    desc = (description or "").strip()
    if desc:
        return f"GitHub sign-in failed: {desc[:180]}"
    return "GitHub sign-in failed. Please try again."


def format_rate_limit_reset(headers: dict) -> str:
    raw = (headers or {}).get("X-RateLimit-Reset")
    if not raw or not str(raw).isdigit():
        return ""
    try:
        reset_dt = datetime.fromtimestamp(int(raw), tz=timezone.utc)
        mins = max(1, int((reset_dt - datetime.now(timezone.utc)).total_seconds() // 60) + 1)
        return f" (resets in ~{mins} min)"
    except (ValueError, OSError, OverflowError):
        return ""


def new_state() -> str:
    """Random value that ties the callback to the browser that started the login (CSRF protection)."""
    return secrets.token_urlsafe(32)


def build_authorize_url(state: str) -> str:
    query = {"client_id": settings.GITHUB_CLIENT_ID, "redirect_uri": settings.GITHUB_REDIRECT_URI,
             "scope": settings.GITHUB_LOGIN_SCOPE, "state": state, "allow_signup": "true"}
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def exchange_code(code: str, redirect_uri: str = None) -> str:
    """Swap the one-time `code` for an access token (needs the client secret, so it happens server-side).

    `redirect_uri` must be the same one used when the authorization started (the sign-in and the private-repository
    "connect" flows use different callbacks)."""
    try:
        r = requests.post(TOKEN_URL, headers={"Accept": "application/json"}, timeout=TIMEOUT, data={
            "client_id": settings.GITHUB_CLIENT_ID, "client_secret": settings.GITHUB_CLIENT_SECRET,
            "code": code, "redirect_uri": redirect_uri or settings.GITHUB_REDIRECT_URI})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise GitHubOAuthError(f"Could not reach GitHub: {exc}")
    if data.get("error"):
        raise GitHubOAuthError(friendly_oauth_error(data.get("error"), data.get("error_description", "")))
    token = data.get("access_token")
    if not token:
        raise GitHubOAuthError(data.get("error_description") or "GitHub did not accept the login code.")
    return token


def fetch_github_profile(access_token: str) -> dict:
    """Return {id, login, name, avatar_url, email, scopes}. `email` is the primary VERIFIED address, or None."""
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"}
    try:
        user = requests.get(API_USER, headers=headers, timeout=TIMEOUT)
        if user.status_code == 401:
            raise GitHubOAuthError("Your GitHub access token is invalid or expired. Please sign in again.")
        if user.status_code in (403, 429):
            raise GitHubOAuthError("GitHub API rate limit reached" + format_rate_limit_reset(user.headers) + ". Please try again shortly.")
        if user.status_code != 200:
            raise GitHubOAuthError("GitHub refused to share your profile.")
        info = user.json()
        email = None
        emails = requests.get(API_EMAILS, headers=headers, timeout=TIMEOUT)
        if emails.status_code == 200:
            verified = [e for e in emails.json() if e.get("verified")]
            primary = next((e for e in verified if e.get("primary")), verified[0] if verified else None)
            email = primary["email"] if primary else None
    except (requests.RequestException, ValueError) as exc:
        raise GitHubOAuthError(f"Could not reach GitHub: {exc}")
    if "id" not in info or "login" not in info:
        raise GitHubOAuthError("GitHub returned an unexpected profile.")
    scopes = [x.strip() for x in user.headers.get("X-OAuth-Scopes", "").split(",") if x.strip()]
    return {"id": info["id"], "login": info["login"], "name": info.get("name"),
            "avatar_url": info.get("avatar_url"), "email": email, "scopes": scopes}


def verify_token_status(access_token: str) -> dict:
    """Check whether a stored GitHub OAuth token is still valid and return rate-limit status."""
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"}
    try:
        resp = requests.get(API_USER, headers=headers, timeout=TIMEOUT)
    except requests.RequestException:
        return {"status": "unreachable", "connected": True, "message": "Could not reach GitHub to verify your token."}
    if resp.status_code == 401:
        return {"status": "revoked", "connected": False, "message": "Your GitHub access expired or was revoked on GitHub. Reconnect your GitHub account."}
    if resp.status_code in (403, 429):
        return {"status": "rate_limited", "connected": True,
                "message": "GitHub API rate limit reached" + format_rate_limit_reset(resp.headers) + "."}
    if resp.status_code != 200:
        return {"status": "error", "connected": True, "message": f"GitHub returned status {resp.status_code}."}
    data = resp.json() if resp.content else {}
    scopes = [x.strip() for x in resp.headers.get("X-OAuth-Scopes", "").split(",") if x.strip()]
    rate_remaining = resp.headers.get("X-RateLimit-Remaining")
    rate_limit = resp.headers.get("X-RateLimit-Limit")
    rate_reset = resp.headers.get("X-RateLimit-Reset")
    return {
        "status": "connected",
        "connected": True,
        "login": data.get("login"),
        "scopes": scopes,
        "rate_limit": {
            "limit": int(rate_limit) if str(rate_limit).isdigit() else None,
            "remaining": int(rate_remaining) if str(rate_remaining).isdigit() else None,
            "reset_at": datetime.fromtimestamp(int(rate_reset), tz=timezone.utc).isoformat().replace("+00:00", "Z")
            if str(rate_reset).isdigit() else None,
        },
    }
