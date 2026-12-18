"""All MongoDB reads/writes live here, so the rest of the code never touches the database directly."""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (this is what MongoDB returns when reading)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_oid(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise ValueError("Invalid id")


def clean(doc):
    """Make a MongoDB document JSON-friendly (ObjectId -> str, datetime -> ISO string)."""
    if isinstance(doc, list):
        return [clean(d) for d in doc]
    if isinstance(doc, dict):
        return {k: clean(v) for k, v in doc.items()}
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, datetime):
        return doc.isoformat() + "Z"
    return doc


class MongoStore:
    def __init__(self, db):
        self.db = db

    # ---------- profiles & recommendation runs ----------
    def save_profile(self, profile: dict, user_id: str = None) -> str:
        doc = {
            "user_id": to_oid(user_id) if user_id else None,
            "name": profile["name"],
            "experience_level": profile["experience_level"],
            "skills": profile["skills"],
            "interests": profile["interests"],
            "created_at": utcnow(),
        }
        return str(self.db.profiles.insert_one(doc).inserted_id)

    def save_run(self, profile_id: str, recommendations: list, meta: dict, user_id: str = None) -> str:
        top = recommendations[0] if recommendations else None
        doc = {
            "user_id": to_oid(user_id) if user_id else None,
            "profile_id": to_oid(profile_id),
            "created_at": utcnow(),
            "summary": {"top_score": top["match_score"] if top else None,       # small preview for the dashboard list
                        "top_title": top["issue_title"] if top else None,
                        "top_repo": top["repo_full_name"] if top else None},
            "meta": meta,
            "recommendations": recommendations,   # embedded array of recommendation documents
        }
        return str(self.db.recommendation_runs.insert_one(doc).inserted_id)

    def get_run(self, run_id: str, user_id: str = None):
        """With user_id the run is returned only if it belongs to that user (anything else looks like 'not found')."""
        query = {"_id": to_oid(run_id)}
        if user_id is not None:
            query["user_id"] = to_oid(user_id)
        doc = self.db.recommendation_runs.find_one(query)
        return clean(doc) if doc else None

    def user_owns(self, collection: str, doc_id: str, user_id: str) -> bool:
        return self.db[collection].count_documents({"_id": to_oid(doc_id), "user_id": to_oid(user_id)}, limit=1) == 1

    # ---------- per-user dashboard ----------
    def recent_runs_for_user(self, user_id: str, limit: int = 10) -> list:
        runs = list(self.db.recommendation_runs.find({"user_id": to_oid(user_id)}, {"recommendations": 0})
                    .sort("created_at", -1).limit(limit))
        profiles = {p["_id"]: p for p in self.db.profiles.find({"_id": {"$in": [r["profile_id"] for r in runs]}})}
        return clean([{
            "run_id": r["_id"], "created_at": r["created_at"],
            "skills": profiles.get(r["profile_id"], {}).get("skills", []),
            "level": profiles.get(r["profile_id"], {}).get("experience_level"),
            "returned": r.get("meta", {}).get("returned", 0),
            "top_score": r.get("summary", {}).get("top_score"),
            "top_title": r.get("summary", {}).get("top_title"),
            "top_repo": r.get("summary", {}).get("top_repo"),
        } for r in runs])

    def user_stats(self, user_id: str) -> dict:
        uid = to_oid(user_id)
        last = self.db.recommendation_runs.find_one({"user_id": uid}, {"created_at": 1}, sort=[("created_at", -1)])
        return {"total_runs": self.db.recommendation_runs.count_documents({"user_id": uid}),
                "feedback_given": self.db.feedback.count_documents({"user_id": uid}),
                "last_run_at": clean(last["created_at"]) if last else None}

    # ---------- feedback ----------
    def save_feedback(self, data: dict) -> str:
        doc = {
            "user_id": to_oid(data["user_id"]) if data.get("user_id") else None,
            "profile_id": to_oid(data["profile_id"]) if data.get("profile_id") else None,
            "run_id": to_oid(data["run_id"]) if data.get("run_id") else None,
            "issue_url": data.get("issue_url"),
            "rating": data.get("rating"),
            "helpful": data.get("helpful"),
            "comment": data.get("comment", ""),
            "created_at": utcnow(),
        }
        return str(self.db.feedback.insert_one(doc).inserted_id)

    # ---------- GitHub response cache ----------
    def cache_get(self, key: str):
        doc = self.db.github_cache.find_one({"_id": key})
        if doc and doc["expires_at"] > utcnow():
            return doc["data"]
        return None

    def cache_set(self, key: str, data, ttl_minutes: int) -> None:
        now = utcnow()
        self.db.github_cache.replace_one(
            {"_id": key},
            {"_id": key, "data": data, "created_at": now, "expires_at": now + timedelta(minutes=ttl_minutes)},
            upsert=True,
        )

    # ---------- admin dashboard ----------
    def admin_stats(self) -> dict:
        db = self.db
        rating = list(db.feedback.aggregate([
            {"$match": {"rating": {"$gte": 1}}},
            {"$group": {"_id": None, "avg": {"$avg": "$rating"}, "n": {"$sum": 1}}},
        ]))
        top_skills = list(db.profiles.aggregate([
            {"$unwind": "$skills"},
            {"$group": {"_id": "$skills", "count": {"$sum": 1}}},
            {"$sort": {"count": -1, "_id": 1}},
            {"$limit": 8},
        ]))
        levels = list(db.profiles.aggregate([
            {"$group": {"_id": "$experience_level", "count": {"$sum": 1}}},
            {"$sort": {"_id": 1}},
        ]))
        return {
            "total_users": db.users.count_documents({}),
            "total_profiles": db.profiles.count_documents({}),
            "total_runs": db.recommendation_runs.count_documents({}),
            "total_feedback": db.feedback.count_documents({}),
            "helpful_yes": db.feedback.count_documents({"helpful": True}),
            "helpful_no": db.feedback.count_documents({"helpful": False}),
            "average_rating": round(rating[0]["avg"], 2) if rating and rating[0]["avg"] is not None else None,
            "rated_count": rating[0]["n"] if rating else 0,
            "top_skills": [{"skill": r["_id"], "count": r["count"]} for r in top_skills],
            "experience_levels": [{"level": r["_id"], "count": r["count"]} for r in levels],
        }

    def recent_feedback(self, limit: int = 20):
        return clean(list(self.db.feedback.find().sort("created_at", -1).limit(limit)))

    def recent_runs(self, limit: int = 20):
        runs = []
        for r in self.db.recommendation_runs.find({}, {"recommendations": 0}).sort("created_at", -1).limit(limit):
            profile = self.db.profiles.find_one({"_id": r["profile_id"]}) or {}
            runs.append(clean({
                "run_id": r["_id"],
                "created_at": r["created_at"],
                "name": profile.get("name", "?"),
                "level": profile.get("experience_level", "?"),
                "skills": profile.get("skills", []),
                "returned": r.get("meta", {}).get("returned", 0),
            }))
        return runs
