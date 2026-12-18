"""RepoLens - FastAPI application (REST API + static frontend)."""
from typing import Optional
from datetime import datetime, timedelta, timezone
import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError

from . import database
from .config import FRONTEND_DIR, settings
from .github_client import GitHubClient, GitHubError, GitHubRateLimitError, get_github_client
from .auth.routes import callback_alias_router as auth_callback_alias_router, router as auth_router
from .auth.security import (create_token, get_current_user, get_user_service, hash_password, set_auth_cookie,
                            verify_password)
from .llm_helper import LLMHelper
from .models.user import PasswordChangeInput, ProfileUpdate, to_public
from .recommender import Recommender, SemanticSimilarity
from .repositories import github_connect
from .semantic import embeddings
from .agents.runtime import default_toolbox_factory
from .agents.service import AgentService
from .agents.routes import get_agent_service, register_handlers as register_agent_handlers, router as agent_router
from .assistant.routes import register_handlers as register_assistant_handlers, router as assistant_router
from .semantic.routes import get_semantic, register_handlers as register_semantic_handlers, router as semantic_router
from .semantic.service import SemanticService
from .repositories.routes import get_service as get_repo_service, register_handlers as register_repo_handlers, router as repositories_router
from .schemas import FeedbackInput, RecommendationRequest
from .contributions import router as contribution_router, apply_feedback
from .store import MongoStore
from .user_service import UserService

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("repolens")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.PRODUCTION:
        if settings.JWT_SECRET_IS_EPHEMERAL or len(settings.ADMIN_KEY) < 32 or not settings.COOKIE_SECURE:
            raise RuntimeError("Production requires strong JWT_SECRET and ADMIN_KEY and COOKIE_SECURE=true")
        if any(not origin.startswith("https://") or "*" in origin for origin in settings.CORS_ORIGINS):
            raise RuntimeError("Production CORS origins must be explicit HTTPS origins")
    try:
        database.create_indexes()
        log.info("MongoDB connected, indexes ready")
    except PyMongoError as exc:
        log.warning("MongoDB not reachable at startup (%s). The API will return 503 until it is running.", exc)
    try:
        service = get_repo_service()
        service.storage.purge_stale_incoming()
        stuck = service.recover_interrupted()
        if stuck:
            log.warning("%d repository import(s) were interrupted by the last shutdown and were marked accordingly", stuck)
        restarted = AgentService(database.get_db(), default_toolbox_factory).recover_interrupted()
        if restarted:
            log.warning("%d agent run(s) were interrupted by the last shutdown; they can be retried", restarted)
    except Exception as exc:                                  # start-up housekeeping must never stop the server
        log.warning("Repository housekeeping skipped (%s)", exc)
    if settings.ADMIN_KEY == "change-me":
        log.warning("ADMIN_KEY is still the default 'change-me' - set your own in .env")
    if settings.JWT_SECRET_IS_EPHEMERAL:
        log.warning("JWT_SECRET is missing or shorter than 32 characters - using a random one, so logins end when the "
                    "server restarts. Set a long random JWT_SECRET in .env.")
    if not settings.github_oauth_enabled:
        log.info("GitHub sign-in is disabled (GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET not set)")
    yield


app = FastAPI(title="RepoLens API", version="3.0.0", lifespan=lifespan,
              description="AI-assisted GitHub repository and issue recommendation (MCA mini project, ~30% milestone)")
# The React app is served from the same origin as the API, so CORS only matters for local dev servers.
# Cookies need explicit origins: "*" together with credentials is not allowed (and not safe).
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
from .enterprise import router as enterprise_router
app.include_router(enterprise_router)
app.include_router(auth_router)
app.include_router(auth_callback_alias_router)
app.include_router(repositories_router)          # Sprint 2: /api/repositories
app.include_router(github_connect.router)        # Sprint 2: /api/auth/github/connect (private repository access)
app.include_router(semantic_router)              # Sprint 3: /api/search/code
app.include_router(agent_router)                 # Sprint 4: /api/agent (LangGraph agents)
app.include_router(assistant_router)             # Sprint 5: /api/assistant (repository chat)
app.include_router(contribution_router)
register_repo_handlers(app)
register_semantic_handlers(app)
register_agent_handlers(app)
register_assistant_handlers(app)


# ---------- dependencies ----------
def get_store() -> MongoStore:
    return MongoStore(database.get_db())


def get_github(store: MongoStore = Depends(get_store)) -> GitHubClient:
    return get_github_client(cache=store)


def require_admin(x_admin_key: str = Header(default="")):
    if not secrets.compare_digest(x_admin_key.encode(), settings.ADMIN_KEY.encode()):
        raise HTTPException(status_code=401, detail="Invalid admin key")


def semantic_embedder():
    """The embedder to use for issue recommendations - only a REAL semantic model qualifies (the offline fallback is just
    fuzzy keyword matching, which TF-IDF already covers)."""
    if not settings.SEMANTIC_RECOMMENDATIONS:
        return None
    try:
        embedder = embeddings.get_embedder()
    except embeddings.EmbeddingUnavailable:
        return None
    return embedder if embedder.is_semantic else None


def attach_related_code(semantic: SemanticService, user_id: str, recs: list, issues: list) -> int:
    """For the top few recommended issues, add the best matching code of the user's own indexed repositories.
    Metadata only (repository, file, function, lines): the user's code is not copied into the stored run."""
    by_key = {(i["repo"]["full_name"], i["number"]): i for i in issues}
    queries = {}
    for rec in recs[:settings.RELATED_CODE_ISSUES]:
        issue = by_key.get((rec["repo_full_name"], rec["issue_number"]))
        if issue:
            queries[(rec["repo_full_name"], rec["issue_number"])] = (issue["title"] + ". " + issue.get("body", "")[:500])
    try:
        found = semantic.related_code(user_id, {f"{k[0]}#{k[1]}": v for k, v in queries.items()})
    except Exception:                                                      # a search aid must never break the recommendations
        log.exception("Related-code lookup failed")
        return 0
    count = 0
    for rec in recs:
        hits = found.get(f"{rec['repo_full_name']}#{rec['issue_number']}")
        if hits:
            rec["related_code"] = hits
            count += 1
    return count


# ---------- error handlers: always return clean JSON {"detail": "..."} ----------
@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = {}
    for e in exc.errors():
        field = str(e["loc"][-1]) if e["loc"] else "body"
        errors[field] = e["msg"].replace("Value error, ", "")
    return JSONResponse(status_code=422, content={"detail": "Please correct the highlighted fields.", "errors": errors})


@app.exception_handler(PyMongoError)
async def mongo_error(request: Request, exc: PyMongoError):
    log.error("MongoDB error: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable. Make sure MongoDB is running."})


@app.exception_handler(GitHubRateLimitError)
async def github_rate_limit(request: Request, exc: GitHubRateLimitError):
    return JSONResponse(status_code=429, content={"detail": str(exc)})


@app.exception_handler(GitHubError)
async def github_error(request: Request, exc: GitHubError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


# ---------- public API ----------
@app.get("/api/ready")
def readiness():
    if not database.ping():
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ready"}


@app.get("/api/health")
def health():
    llm = LLMHelper()
    return {"status": "ok", "database": "connected" if database.ping() else "unreachable",
            "github_token_configured": bool(settings.GITHUB_TOKEN), "llm_enabled": llm.enabled}


# ---------- protected API (needs a logged-in user) ----------
@app.post("/api/recommendations")
def create_recommendations(payload: RecommendationRequest = Body(default_factory=RecommendationRequest),
                           user: dict = Depends(get_current_user), store: MongoStore = Depends(get_store),
                           github: GitHubClient = Depends(get_github), semantic: SemanticService = Depends(get_semantic)):
    # Anything the request leaves out comes from the user's saved profile.
    data = {
        "name": user["name"],
        "experience_level": payload.experience_level or user.get("experience_level", "beginner"),
        "skills": payload.skills if payload.skills is not None else user.get("skills", []),
        "interests": payload.interests if payload.interests is not None else user.get("interests", []),
    }
    if not data["skills"]:
        return JSONResponse(status_code=422, content={"detail": "Add at least one skill to your profile first.",
                                                      "errors": {"skills": "Add at least one skill"}})
    user_id = str(user["_id"])
    profile_id = store.save_profile(data, user_id=user_id)   # saved first: if MongoDB is down we fail before using GitHub quota

    repos, issues = github.find_candidates(data, max_repos=settings.MAX_REPOS)
    embedder = semantic_embedder()           # None unless a real (semantic) embedding model is available
    semantic_scores = SemanticSimilarity(embedder).scores(data, issues) if embedder else None
    recs = Recommender().recommend(data, issues, limit=settings.MAX_RESULTS, semantic=semantic_scores)
    recs = apply_feedback(store.db, user_id, recs)
    related = attach_related_code(semantic, user_id, recs, issues) if embedder else 0

    llm = LLMHelper()
    llm_used = False
    if payload.use_ai_summary and llm.enabled:
        for rec in recs[:3]:                       # only the top 3, to keep cost and time low
            rec["ai_summary"] = llm.summarize(data, rec)
            llm_used = llm_used or rec["ai_summary"] is not None

    meta = {"repos_searched": len(repos), "issues_considered": len(issues), "returned": len(recs),
            "github_calls": github.api_calls, "cache_hits": github.cache_hits, "llm_used": llm_used,
            "semantic_used": semantic_scores is not None, "embedding_model": embedder.model if semantic_scores is not None else None,
            "related_code_found": related}
    run_id = store.save_run(profile_id, recs, meta, user_id=user_id)
    message = None if recs else "No matching open issues were found. Try different or broader skills."
    return {"profile_id": profile_id, "run_id": run_id, "meta": meta, "message": message, "recommendations": recs}


@app.get("/api/recommendations/{run_id}")
def get_recommendations(run_id: str, user: dict = Depends(get_current_user), store: MongoStore = Depends(get_store)):
    try:
        run = store.get_run(run_id, user_id=str(user["_id"]))      # someone else's run is reported as "not found"
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid run id")
    if run is None:
        raise HTTPException(status_code=404, detail="Recommendation run not found")
    return run


@app.post("/api/feedback", status_code=201)
def submit_feedback(feedback: FeedbackInput, user: dict = Depends(get_current_user), store: MongoStore = Depends(get_store)):
    user_id = str(user["_id"])
    data = feedback.model_dump()
    if data.get("profile_id") and not store.user_owns("profiles", data["profile_id"], user_id):
        raise HTTPException(status_code=404, detail="Profile not found")
    if data.get("run_id") and not store.user_owns("recommendation_runs", data["run_id"], user_id):
        raise HTTPException(status_code=404, detail="Recommendation run not found")
    feedback_id = store.save_feedback({**data, "user_id": user_id})
    return {"id": feedback_id, "message": "Thank you for your feedback!"}


@app.get("/api/dashboard")
def dashboard(user: dict = Depends(get_current_user), store: MongoStore = Depends(get_store)):
    """Everything the user's dashboard page needs, restricted to the logged-in user's own records."""
    user_id = str(user["_id"])
    stats = store.user_stats(user_id)
    stats["repositories"] = store.db.repositories.count_documents({"user_id": user["_id"]})
    return {"user": to_public(user), "stats": stats,
            "recent_runs": store.recent_runs_for_user(user_id, limit=10)}


@app.get("/api/users/me")
def get_my_profile(user: dict = Depends(get_current_user)):
    return {"user": to_public(user)}


@app.patch("/api/users/me")
def update_my_profile(changes: ProfileUpdate, user: dict = Depends(get_current_user),
                      users: UserService = Depends(get_user_service)):
    updated = users.update_profile(user["_id"], changes.model_dump(exclude_unset=True))
    return {"user": to_public(updated)}


@app.post("/api/users/me/password")
def change_my_password(data: PasswordChangeInput, user: dict = Depends(get_current_user),
                       users: UserService = Depends(get_user_service)):
    if not user.get("password_hash"):
        raise HTTPException(status_code=400, detail="Your account signs in with GitHub, so it has no password to change.")
    if not verify_password(data.current_password, user["password_hash"]):
        raise HTTPException(status_code=403, detail="Current password is incorrect.")
    updated = users.set_password(user["_id"], hash_password(data.new_password))
    response = JSONResponse({"message": "Password changed. Other devices have been logged out."})
    set_auth_cookie(response, create_token(str(updated["_id"]), updated["token_version"]))   # keep THIS browser logged in
    return response


@app.post("/api/presence", status_code=204)
def record_presence(payload: Optional[dict] = Body(default=None), user: dict = Depends(get_current_user)):
    update = {"$max": {"last_online_at": datetime.now(timezone.utc)}}
    raw_page = payload.get("page") if isinstance(payload, dict) else None
    if isinstance(raw_page, str):
        page = raw_page.split("?")[0].split("#")[0].strip()
        if page.startswith("/") and len(page) <= 100:
            update["$set"] = {"last_online_page": page}
    database.get_db().users.update_one({"_id": user["_id"]}, update)
    return Response(status_code=204)


@app.get("/api/admin/online", dependencies=[Depends(require_admin)])
def online_users(response: Response):
    response.headers["Cache-Control"] = "no-store"
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=60)
    db = database.get_db()
    flt = {"last_online_at": {"$gt": cutoff}}
    count = db.users.count_documents(flt)
    cursor = db.users.find(
        flt,
        {"name": 1, "email": 1, "github_login": 1, "experience_level": 1, "last_online_at": 1, "last_online_page": 1},
    ).sort("last_online_at", -1).limit(100)
    users = []
    for u in cursor:
        seen = u.get("last_online_at")
        if seen is not None:
            seen_utc = seen.replace(tzinfo=timezone.utc) if seen.tzinfo is None else seen.astimezone(timezone.utc)
            seen_iso = seen_utc.isoformat().replace("+00:00", "Z")
        else:
            seen_iso = None
        users.append({
            "id": str(u["_id"]),
            "name": u.get("name", ""),
            "email": u.get("email"),
            "github_login": u.get("github_login"),
            "experience_level": u.get("experience_level", "beginner"),
            "last_online_at": seen_iso,
            "page": u.get("last_online_page"),
        })
    return {"online": count, "users": users}


# ---------- admin API (needs X-Admin-Key header) ----------
@app.get("/api/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats(store: MongoStore = Depends(get_store)):
    return store.admin_stats()


@app.get("/api/admin/feedback", dependencies=[Depends(require_admin)])
def admin_feedback(limit: int = Query(20, ge=1, le=100), store: MongoStore = Depends(get_store)):
    return store.recent_feedback(limit)


@app.get("/api/admin/runs", dependencies=[Depends(require_admin)])
def admin_runs(limit: int = Query(20, ge=1, le=100), store: MongoStore = Depends(get_store)):
    return store.recent_runs(limit)


# ---------- frontend (must be mounted last) ----------
@app.get("/admin", include_in_schema=False)
def admin_page():
    """The React app handles /admin itself; the legacy build has admin.html instead."""
    index = FRONTEND_DIR / "index.html"
    legacy = FRONTEND_DIR / "admin.html"
    return FileResponse(str(legacy if legacy.exists() else index))


@app.get("/login", include_in_schema=False)
@app.get("/register", include_in_schema=False)
@app.get("/enterprise", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
@app.get("/contributions", include_in_schema=False)
@app.get("/discover", include_in_schema=False)
@app.get("/runs/{run_id}", include_in_schema=False)
def spa_page(run_id: str = ""):
    """Client-side pages of the React app: always answer with index.html (React shows the right page)."""
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/repositories", include_in_schema=False)
@app.get("/repositories/{repo_id}", include_in_schema=False)
@app.get("/repositories/{repo_id}/assistant", include_in_schema=False)
@app.get("/search", include_in_schema=False)
@app.get("/agent", include_in_schema=False)
@app.get("/agent/{run_id}", include_in_schema=False)
def repositories_page(repo_id: str = ""):
    return FileResponse(str(FRONTEND_DIR / "index.html"))


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
