"""Password hashing, JWT creation/verification and the FastAPI dependency that protects routes.

* Passwords: scrypt (memory-hard, in Python's standard library) with a random salt per password.
* Sessions: a signed JWT stored in an HttpOnly cookie (JavaScript cannot read it, which blocks token theft
  through XSS). The same token is also accepted as "Authorization: Bearer <token>" for API clients.
"""
import base64
import hashlib
import hmac
import secrets
import time
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, Response

from .. import database
from ..config import settings
from ..user_service import UserService

ALGORITHM = "HS256"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 14, 8, 1


# ---------- passwords ----------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    """Constant-time check. Never raises: a malformed hash simply fails."""
    try:
        scheme, n, r, p, salt, expected = (stored or "").split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(digest, base64.b64decode(expected))
    except Exception:
        return False


# Used so that "unknown e-mail" costs the same time as "wrong password" (stops account enumeration by timing).
_DUMMY_HASH = hash_password("dummy-password-1")


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


# ---------- tokens ----------
def create_token(user_id: str, token_version: int = 0) -> str:
    now = int(time.time())
    payload = {"sub": user_id, "tv": token_version, "iat": now, "exp": now + settings.JWT_EXPIRE_MINUTES * 60}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        return None


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(settings.COOKIE_NAME, token, max_age=settings.JWT_EXPIRE_MINUTES * 60, httponly=True,
                        samesite="lax", secure=settings.COOKIE_SECURE, path="/")


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(settings.COOKIE_NAME, path="/", httponly=True, samesite="lax", secure=settings.COOKIE_SECURE)


# ---------- dependencies ----------
def get_user_service() -> UserService:
    return UserService(database.get_db())


def _token_from_request(request: Request) -> Optional[str]:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(settings.COOKIE_NAME)


def get_current_user(request: Request, users: UserService = Depends(get_user_service)) -> dict:
    """Protects a route: returns the logged-in user's document or answers 401."""
    unauthorized = HTTPException(status_code=401, detail="Please log in to continue.", headers={"WWW-Authenticate": "Bearer"})
    token = _token_from_request(request)
    payload = decode_token(token) if token else None
    if not payload:
        raise unauthorized
    user = users.get_by_id(payload["sub"])
    # token_version changes when the password changes, which instantly invalidates every older token
    if user is None or int(payload.get("tv", 0)) != int(user.get("token_version", 0)):
        raise unauthorized
    return user
