"""Request validation and the public JSON shape of a repository (never includes disk paths, owner ids or tokens)."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from .github_import import REPO_RE, parse_github_url, validate_branch
from .github_push import validate_target_branch

NAME_CLEAN = re.compile(r"[^A-Za-z0-9 ._\-]")


def clean_repo_name(value: str, fallback: str = "repository") -> str:
    name = NAME_CLEAN.sub("", (value or "").strip())[:80].strip(" .")
    return name or fallback


def _check_token(v):
    v = (v or "").strip()
    if not v:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,255}", v):
        raise ValueError("That does not look like a GitHub token")
    return v


class GitHubImportInput(BaseModel):
    url: str = Field(max_length=300)
    branch: Optional[str] = Field(default=None, max_length=200)
    # A personal access token for THIS import only (not stored). Leave empty to use the connected GitHub account.
    token: Optional[str] = Field(default=None, max_length=255)

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        parse_github_url(v)                          # raises ValueError with a readable message
        return v.strip()

    @field_validator("branch")
    @classmethod
    def check_branch(cls, v):
        return validate_branch(v)

    @field_validator("token")
    @classmethod
    def check_token(cls, v):
        return _check_token(v)


class GitHubSyncInput(BaseModel):
    branch: Optional[str] = Field(default=None, max_length=200)
    token: Optional[str] = Field(default=None, max_length=255)

    @field_validator("branch")
    @classmethod
    def check_branch(cls, v):
        return validate_branch(v)

    @field_validator("token")
    @classmethod
    def check_token(cls, v):
        return _check_token(v)


class NewRepoInput(BaseModel):
    name: str = Field(max_length=100)
    private: bool = True
    description: str = Field(default="", max_length=300)

    @field_validator("name")
    @classmethod
    def check_name(cls, v):
        v = v.strip()
        if not REPO_RE.match(v) or v in (".", ".."):
            raise ValueError("Repository names may contain letters, numbers, dots, dashes and underscores")
        return v


class PushInput(BaseModel):
    """What to push and where. Nothing happens unless `confirm` is true."""
    confirm: bool = False
    target: Optional[str] = Field(default=None, max_length=300)          # "owner/repo"; default: the repository it was imported from
    create: Optional[NewRepoInput] = None                                 # ...or create a new GitHub repository
    mode: Literal["new_branch", "existing_branch"] = "new_branch"         # new branch is the safe default
    base_branch: Optional[str] = Field(default=None, max_length=200)
    new_branch: Optional[str] = Field(default=None, max_length=200)
    message: Optional[str] = Field(default=None, max_length=200)
    delete_removed: bool = False
    token: Optional[str] = Field(default=None, max_length=255)

    @field_validator("target")
    @classmethod
    def check_target(cls, v):
        if v is None or not v.strip():
            return None
        parse_github_url(v)
        return v.strip()

    @field_validator("base_branch")
    @classmethod
    def check_base(cls, v):
        return validate_branch(v)

    @field_validator("new_branch")
    @classmethod
    def check_new(cls, v):
        return validate_target_branch(v)

    @field_validator("message")
    @classmethod
    def check_message(cls, v):
        v = (v or "").strip()
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v) or None

    @field_validator("token")
    @classmethod
    def check_token(cls, v):
        return _check_token(v)


def _iso(value):
    return value.isoformat() + "Z" if value else None


def _public_semantic(sem) -> dict:
    """The state of the search index (Sprint 3). Never includes disk paths."""
    if not sem:
        return {"status": "none"}
    return {"status": sem.get("status", "none"), "message": sem.get("message"), "backend": sem.get("backend"),
            "model": sem.get("model"), "chunks": sem.get("chunks", 0), "files": sem.get("files", 0),
            "indexed_version": sem.get("indexed_version"), "indexed_at": _iso(sem.get("indexed_at")),
            "skipped": sem.get("skipped", []), "capped": bool(sem.get("capped"))}


def to_public_repo(doc: dict) -> dict:
    github = doc.get("github")
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "source": doc.get("source"),
        "status": doc.get("status"),
        "status_message": doc.get("status_message"),
        "operation": doc.get("operation"),
        "last_error": ({"message": doc["last_error"].get("message"), "at": _iso(doc["last_error"].get("at"))}
                       if doc.get("last_error") else None),
        "version": doc.get("version", 0),
        "github": ({k: github.get(k) for k in ("full_name", "url", "branch", "default_branch", "private", "commit_sha",
                                              "description", "stars", "access")} if github else None),
        "push": ({**{k: v for k, v in doc["push"].items() if k != "at"}, "at": _iso(doc["push"].get("at"))} if doc.get("push") else None),
        "primary_language": doc.get("primary_language"),
        "languages": doc.get("languages", []),
        "frameworks": doc.get("frameworks", []),
        "manifests": doc.get("manifests", []),
        "stats": doc.get("stats", {}),
        "semantic": _public_semantic(doc.get("semantic")),
        "created_at": _iso(doc.get("created_at")),
        "updated_at": _iso(doc.get("updated_at")),
        "last_synced_at": _iso(doc.get("last_synced_at")),
    }
