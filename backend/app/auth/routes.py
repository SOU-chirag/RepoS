"""Authentication endpoints, mounted under /api/auth."""
import logging
import secrets
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from ..config import settings
from ..models.user import LoginInput, RegisterInput, to_public
from ..store import utcnow
from ..token_crypto import decrypt_token, encrypt_token
from ..user_service import EmailTakenError, GitHubAccountConflict, UserService
from . import github_oauth
from .github_oauth import GitHubOAuthError, friendly_oauth_error, verify_token_status
from .security import (burn_password_check, clear_auth_cookie, create_token, get_current_user, get_user_service,
                       hash_password, set_auth_cookie, verify_password)

log = logging.getLogger("repolens.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])
callback_alias_router = APIRouter(include_in_schema=False)

STATE_COOKIE = "repolens_oauth_state"
STATE_COOKIE_PATH = "/"
BAD_LOGIN = "Incorrect e-mail or password."          # same message for "no such user" and "wrong password"


def _session_response(user: dict, status_code: int = 200) -> Response:
    from fastapi.responses import JSONResponse
    response = JSONResponse({"user": to_public(user)}, status_code=status_code)
    set_auth_cookie(response, create_token(str(user["_id"]), user.get("token_version", 0)))
    return response


@router.post("/register", status_code=201)
def register(data: RegisterInput, users: UserService = Depends(get_user_service)):
    try:
        user = users.create_user(data.name, data.email, hash_password(data.password))
    except EmailTakenError:
        raise HTTPException(status_code=409, detail="An account with this e-mail already exists. Try logging in.")
    return _session_response(user, 201)


@router.post("/login")
def login(data: LoginInput, users: UserService = Depends(get_user_service)):
    user = users.get_by_email(data.email)
    if user is None or not user.get("password_hash"):
        burn_password_check(data.password)            # keep timing similar whether or not the account exists
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    if not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    users.record_login(user["_id"])
    return _session_response(user)


@router.post("/logout")
def logout():
    response = Response(status_code=204)
    clear_auth_cookie(response)
    return response


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": to_public(user)}


@router.get("/providers")
def providers():
    """Lets the React app decide whether to show the 'Continue with GitHub' button."""
    return {"github": settings.github_oauth_enabled}


# ---------- GitHub OAuth ----------
@router.get("/github/login")
def github_login():
    if not settings.github_oauth_enabled:
        raise HTTPException(status_code=503, detail="GitHub sign-in is not configured on this server.")
    state = github_oauth.new_state()
    response = RedirectResponse(github_oauth.build_authorize_url(state), status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax", secure=settings.COOKIE_SECURE, path=STATE_COOKIE_PATH)
    return response


def _login_error(message: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?error={quote(message)}", status_code=302)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH)
    return response


@router.get("/github/callback")
def github_callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = "",
                    users: UserService = Depends(get_user_service)):
    if not settings.github_oauth_enabled:
        return _login_error("GitHub sign-in is not configured.")
    if error:
        return _login_error("GitHub sign-in was cancelled." if error == "access_denied" else friendly_oauth_error(error, error_description))
    expected = request.cookies.get(STATE_COOKIE, "")
    if not code or not state or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
        return _login_error("The GitHub sign-in could not be verified. Please try again.")
    try:
        access_token = github_oauth.exchange_code(code)
        profile = github_oauth.fetch_github_profile(access_token)
        user = users.upsert_github_user(profile)
        if "repo" in profile.get("scopes", []):
            # Signing in with GitHub also connects the account: RepoLens can now pull from (and, when the user asks,
            # push to) their repositories. The token is stored encrypted and is never sent to the browser.
            users.set_github_connection(user["_id"], {"token_enc": encrypt_token(access_token), "login": profile["login"],
                                                       "scopes": profile["scopes"], "connected_at": utcnow()})
    except GitHubOAuthError as exc:
        log.warning("GitHub OAuth failed: %s", exc)
        msg = str(exc) if any(w in str(exc).lower() for w in ("rate limit", "expired", "mismatch")) else "GitHub sign-in failed. Please try again."
        return _login_error(msg)
    except GitHubAccountConflict:
        return _login_error("An account with your GitHub e-mail already exists. Log in with your password instead, then connect GitHub from your Dashboard.")
    response = RedirectResponse("/dashboard", status_code=302)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH)
    set_auth_cookie(response, create_token(str(user["_id"]), user.get("token_version", 0)))
    return response


@router.get("/github/status")
def github_status(verify: bool = False, user: dict = Depends(get_current_user), users: UserService = Depends(get_user_service)):
    """Report the health of the logged-in user's GitHub OAuth connection without ever exposing the token."""
    conn = user.get("github_connection") or {}
    token = decrypt_token(conn.get("token_enc"))
    if not token:
        return {
            "oauth_available": settings.github_oauth_enabled,
            "connected": False,
            "status": "disconnected",
            "login": user.get("github_login"),
            "scopes": [],
            "message": "No GitHub repository access connected.",
        }
    if not verify:
        status = conn.get("status") or "connected"
        return {
            "oauth_available": settings.github_oauth_enabled,
            "connected": status == "connected",
            "status": status,
            "login": conn.get("login") or user.get("github_login"),
            "scopes": conn.get("scopes", []),
            "message": conn.get("status_message"),
        }
    live = verify_token_status(token)
    if live["status"] == "revoked":
        users.mark_github_connection_status(user["_id"], "revoked", live["message"])
    elif live["status"] == "connected":
        users.mark_github_connection_status(user["_id"], "connected", None)
    return {
        "oauth_available": settings.github_oauth_enabled,
        "login": live.get("login") or conn.get("login") or user.get("github_login"),
        "scopes": live.get("scopes") or conn.get("scopes", []),
        **{k: v for k, v in live.items() if k not in ("login", "scopes")},
    }


callback_alias_router.add_api_route("/auth/github/callback", github_callback, methods=["GET"])
