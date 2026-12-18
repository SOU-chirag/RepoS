"""MongoDB connection (pymongo). The connection is created lazily on first use."""
import logging

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from .config import settings

log = logging.getLogger("repolens.db")
_client = None


def get_client() -> MongoClient:
    global _client
    if _client is None:
        # serverSelectionTimeoutMS: fail fast (3 s) instead of hanging when MongoDB is down
        _client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=3000)
    return _client


def get_db():
    return get_client()[settings.MONGO_DB_NAME]


def ping() -> bool:
    """Return True only if a real round-trip to MongoDB succeeds."""
    try:
        get_client().admin.command("ping")
        return True
    except PyMongoError as exc:
        log.warning("MongoDB ping failed: %s", exc)
        return False


def create_indexes() -> None:
    """Create indexes (safe to call repeatedly)."""
    db = get_db()
    for name, date in (("events","at"),("answers","at"),("tasks","updated"),("articles","updated")):
        db[name].create_index([("org",1),(date,-1)])
    # users: e-mail and GitHub id must be unique. sparse=True ignores users that do not have the field
    # (a GitHub-only user has no e-mail, a password user has no github_id).
    db.users.create_index("last_online_at", sparse=True)
    db.users.create_index("email", unique=True, sparse=True)
    db.users.create_index("github_id", unique=True, sparse=True)
    db.profiles.create_index("user_id")
    db.recommendation_runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    db.repo_recommendation_runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    db.feedback.create_index("user_id")
    db.profiles.create_index([("created_at", DESCENDING)])
    db.recommendation_runs.create_index([("profile_id", ASCENDING)])
    db.recommendation_runs.create_index([("created_at", DESCENDING)])
    db.feedback.create_index([("created_at", DESCENDING)])
    db.feedback.create_index([("issue_url", ASCENDING)])
    # Sprint 2: repositories. Always queried together with user_id (ownership), so user_id leads every index.
    db.repositories.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    db.repositories.create_index([("user_id", ASCENDING), ("github.full_name_lower", ASCENDING)], sparse=True)
    db.repositories.create_index("status")
    if db.repository_files.index_information().get("repo_id_1", {}).get("unique"):
        db.repository_files.drop_index("repo_id_1")
    db.repository_files.create_index([("repo_id", ASCENDING), ("path", ASCENDING)])
    db.repository_files.create_index("user_id")
    # Sprint 3: searchable code chunks (the vectors themselves live in a local index file per repository)
    db.code_chunks.create_index([("repo_id", ASCENDING), ("generation", ASCENDING), ("chunk_id", ASCENDING)])
    db.code_chunks.create_index([("repo_id", ASCENDING), ("generation", ASCENDING), ("language", ASCENDING)])
    db.code_chunks.create_index("user_id")
    # Sprint 4: agent runs and the persisted LangGraph checkpoints (thread_id == run id)
    db.agent_runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    db.agent_runs.create_index("status")
    db.agent_checkpoints.create_index([("thread_id", ASCENDING), ("checkpoint_ns", ASCENDING), ("checkpoint_id", DESCENDING)])
    db.agent_checkpoint_blobs.create_index("thread_id")
    db.agent_checkpoint_writes.create_index("thread_id")
    # Sprint 5: assistant conversations (messages embedded); always read together with user_id
    db.assistant_conversations.create_index([("user_id", ASCENDING), ("repo_id", ASCENDING), ("updated_at", DESCENDING)])
    db.contributions.create_index([("user_id", ASCENDING), ("issue_url", ASCENDING)], unique=True)
    db.contributions.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    # TTL index: MongoDB deletes cache documents automatically after expires_at
    db.github_cache.create_index("expires_at", expireAfterSeconds=0)
