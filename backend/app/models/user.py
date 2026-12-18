"""User models: request validation (Pydantic) and the shape of a user document in MongoDB.

users collection
    _id, email (unique, lower-case, absent for GitHub users without a usable email), password_hash (absent for
    GitHub-only users), name, experience_level, skills[], interests[], bio, github_id (unique), github_login,
    avatar_url, token_version, created_at, updated_at, last_login_at,
    github_connection {token_enc, login, scopes, connected_at}  (private-repository access; token is encrypted)
"""
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from ..schemas import NAME_PATTERN, _clean_tags

# Simple, practical e-mail check (the real proof of an address is a verification mail, which is out of scope).
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")

# Fields that may NEVER leave the server.
PRIVATE_FIELDS = {"password_hash", "token_version", "github_connection"}


def validate_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must have at least 8 characters")
    if len(value) > 128:
        raise ValueError("Password may have at most 128 characters")
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain at least one letter and one number")
    return value


def _check_name(v: str) -> str:
    v = v.strip()
    if len(v) < 2:
        raise ValueError("Name must have at least 2 characters")
    if not NAME_PATTERN.match(v):
        raise ValueError("Name may contain only letters, numbers, spaces and . ' -")
    return v


def _check_email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 254 or not EMAIL_PATTERN.match(v):
        raise ValueError("Enter a valid e-mail address")
    return v


class RegisterInput(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return _check_name(v)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _check_email(v)

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:
        return validate_password(v)


class LoginInput(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def lower_email(cls, v: str) -> str:
        return v.strip().lower()


class PasswordChangeInput(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, v: str) -> str:
        return validate_password(v)


class ProfileUpdate(BaseModel):
    """What a user may edit on their own profile. Every field is optional (PATCH-style update)."""
    name: Optional[str] = Field(default=None, min_length=2, max_length=60)
    experience_level: Optional[Literal["beginner", "intermediate", "advanced"]] = None
    skills: Optional[List[str]] = Field(default=None, max_length=10)
    interests: Optional[List[str]] = Field(default=None, max_length=5)
    bio: Optional[str] = Field(default=None, max_length=300)
    enterprise_tutorial_seen: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def check_name(cls, v):
        return None if v is None else _check_name(v)

    @field_validator("skills")
    @classmethod
    def check_skills(cls, v):
        return None if v is None else _clean_tags(v, "skill", normalize=True)

    @field_validator("interests")
    @classmethod
    def check_interests(cls, v):
        return None if v is None else _clean_tags(v, "interest", normalize=False)

    @field_validator("bio")
    @classmethod
    def strip_bio(cls, v):
        return None if v is None else v.strip()


def to_public(doc: dict) -> dict:
    """Convert a users document to the JSON a client may see (no hash, no token version, no tokens)."""
    conn = doc.get("github_connection") or {}
    has_token = bool(conn.get("token_enc"))
    gh_status = conn.get("status") or ("connected" if has_token else "disconnected")
    if not has_token:
        gh_status = "disconnected"
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "email": doc.get("email"),
        "experience_level": doc.get("experience_level", "beginner"),
        "skills": doc.get("skills", []),
        "interests": doc.get("interests", []),
        "bio": doc.get("bio", ""),
        "github_login": doc.get("github_login") or (conn.get("login") if has_token else None),
        "avatar_url": doc.get("avatar_url"),
        "github_connected": has_token and gh_status == "connected",
        "github_status": gh_status,
        "github_status_message": conn.get("status_message") if has_token else None,
        "github_scopes": conn.get("scopes", []) if has_token else [],
        "enterprise_tutorial_seen": bool(doc.get("enterprise_tutorial_seen", False)),
        "has_password": bool(doc.get("password_hash")),
        "created_at": doc["created_at"].isoformat() + "Z" if doc.get("created_at") else None,
    }
