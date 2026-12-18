"""All user-account database operations (the `users` collection) live here.

Routes call this class; it never knows about HTTP. Other collections stay in store.py.
"""
from datetime import datetime
from typing import Optional

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from .store import to_oid, utcnow


class EmailTakenError(Exception):
    """The e-mail address already belongs to another account."""


class GitHubAccountConflict(Exception):
    """GitHub sign-in would collide with an existing password account (see upsert_github_user)."""


class UserService:
    def __init__(self, db):
        self.db = db

    # ---------- reads ----------
    def get_by_id(self, user_id: str) -> Optional[dict]:
        try:
            return self.db.users.find_one({"_id": to_oid(user_id)})
        except ValueError:
            return None

    def get_by_email(self, email: str) -> Optional[dict]:
        return self.db.users.find_one({"email": email.strip().lower()})

    # ---------- password accounts ----------
    def create_user(self, name: str, email: str, password_hash: str) -> dict:
        now = utcnow()
        doc = {
            "name": name, "email": email.strip().lower(), "password_hash": password_hash,
            "experience_level": "beginner", "skills": [], "interests": [], "bio": "",
            "token_version": 0, "created_at": now, "updated_at": now, "last_login_at": now,
        }
        try:
            doc["_id"] = self.db.users.insert_one(doc).inserted_id
        except DuplicateKeyError:
            raise EmailTakenError()
        return doc

    def record_login(self, user_id: ObjectId) -> None:
        self.db.users.update_one({"_id": user_id}, {"$set": {"last_login_at": utcnow()}})

    # ---------- GitHub accounts ----------
    def upsert_github_user(self, gh: dict) -> dict:
        """Find the user for a GitHub identity or create one.

        `gh` = {id, login, name, avatar_url, email (verified primary e-mail or None)}.

        SECURITY: we do NOT silently attach a GitHub login to an existing password account that has the same
        e-mail. Our own sign-up does not verify e-mail ownership, so someone could pre-register a victim's
        address and later share the account with them. Such a clash is refused instead.
        """
        now = utcnow()
        github_id = int(gh["id"])
        existing = self.db.users.find_one({"github_id": github_id})
        if existing:
            self.db.users.update_one({"_id": existing["_id"]}, {"$set": {
                "github_login": gh["login"], "avatar_url": gh.get("avatar_url"), "last_login_at": now}})
            return self.db.users.find_one({"_id": existing["_id"]})

        email = (gh.get("email") or "").strip().lower() or None
        if email and self.get_by_email(email):
            raise GitHubAccountConflict()
        doc = {
            "name": (gh.get("name") or gh["login"])[:60], "github_id": github_id, "github_login": gh["login"],
            "avatar_url": gh.get("avatar_url"), "experience_level": "beginner", "skills": [], "interests": [],
            "bio": "", "token_version": 0, "created_at": now, "updated_at": now, "last_login_at": now,
        }
        if email:                                   # field is left out (not null) so the sparse unique index ignores it
            doc["email"] = email
        try:
            doc["_id"] = self.db.users.insert_one(doc).inserted_id
        except DuplicateKeyError:
            raise GitHubAccountConflict()
        return doc

    # ---------- profile ----------
    def update_profile(self, user_id: ObjectId, changes: dict) -> dict:
        allowed_keys = {"name", "experience_level", "skills", "interests", "bio", "enterprise_tutorial_seen"}
        allowed = {k: v for k, v in changes.items() if k in allowed_keys and v is not None}
        allowed["updated_at"] = utcnow()
        self.db.users.update_one({"_id": user_id}, {"$set": allowed})
        return self.db.users.find_one({"_id": user_id})

    def set_enterprise_tutorial_seen(self, user_id: ObjectId, seen: bool = True) -> dict:
        self.db.users.update_one({"_id": user_id}, {"$set": {"enterprise_tutorial_seen": bool(seen), "updated_at": utcnow()}})
        return self.db.users.find_one({"_id": user_id})

    def set_password(self, user_id: ObjectId, password_hash: str) -> dict:
        """Store a new hash and bump token_version so every previously issued token stops working."""
        self.db.users.update_one({"_id": user_id}, {"$set": {"password_hash": password_hash, "updated_at": utcnow()},
                                                    "$inc": {"token_version": 1}})
        return self.db.users.find_one({"_id": user_id})

    # ---------- GitHub connection for private repositories (Sprint 2) ----------
    def set_github_connection(self, user_id: ObjectId, connection: dict) -> None:
        """`connection` = {token_enc (encrypted!), login, scopes, connected_at}. The plain token is never stored."""
        payload = {
            "status": "connected",
            "status_message": None,
            "checked_at": utcnow(),
            **connection,
        }
        self.db.users.update_one({"_id": user_id}, {"$set": {"github_connection": payload, "updated_at": utcnow()}})

    def mark_github_connection_status(self, user_id: ObjectId, status: str, message: Optional[str] = None) -> None:
        """Update the health state of an existing stored GitHub connection (e.g. 'revoked' or 'expired')."""
        self.db.users.update_one(
            {"_id": user_id, "github_connection": {"$exists": True}},
            {"$set": {
                "github_connection.status": status,
                "github_connection.status_message": message,
                "github_connection.checked_at": utcnow(),
                "updated_at": utcnow(),
            }},
        )

    def clear_github_connection(self, user_id: ObjectId) -> None:
        self.db.users.update_one({"_id": user_id}, {"$unset": {"github_connection": ""}, "$set": {"updated_at": utcnow()}})
