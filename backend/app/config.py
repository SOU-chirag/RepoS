"""Application settings, read from environment variables (or a .env file)."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]      # .../RepoLens
# The React app is built into frontend/dist (npm run build). If it has not been built, FastAPI falls back to the
# old no-build HTML/JS version in frontend_legacy/ so the API can still be demonstrated on its own.
_REACT_DIST = ROOT_DIR / "frontend" / "dist"
FRONTEND_DIR = _REACT_DIST if (_REACT_DIST / "index.html").exists() else ROOT_DIR / "frontend_legacy"

load_dotenv(ROOT_DIR / ".env")


def _bool(value: str) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self):
        self.PRODUCTION = _bool(os.getenv("PRODUCTION", "false"))
        self.MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
        self.MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "repolens")
        self.GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
        self.ADMIN_KEY = os.getenv("ADMIN_KEY", "change-me")
        self.CACHE_TTL_MINUTES = int(os.getenv("CACHE_TTL_MINUTES", "60"))
        self.MAX_REPOS = int(os.getenv("MAX_REPOS", "6"))          # repos whose issues we read
        self.MAX_RESULTS = int(os.getenv("MAX_RESULTS", "20"))     # issues returned to the user
        self.LLM_ENABLED = _bool(os.getenv("LLM_ENABLED", "false"))
        self.LLM_API_URL = os.getenv("LLM_API_URL", "https://api.openai.com/v1/chat/completions")
        self.LLM_API_KEY = os.getenv("LLM_API_KEY", "")
        self.LLM_MODEL = os.getenv("LLM_MODEL", "")

        # --- Groq LLM integration (AI repository recommendations & reasoning) ---
        self.GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
        self.GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile"
        self.GROQ_API_URL = os.getenv("GROQ_API_URL", "https://api.groq.com/openai/v1/chat/completions").strip()
        self.GROQ_TIMEOUT = int(os.getenv("GROQ_TIMEOUT", "30"))
        self.GROQ_ENABLED = _bool(os.getenv("GROQ_ENABLED", "true" if self.GROQ_API_KEY else "false"))
        self.ENTERPRISE_AI = _bool(os.getenv("ENTERPRISE_AI", "false"))

        # --- authentication (Sprint 1) ---
        # JWT_SECRET signs the login tokens. If it is missing we make a random one, which is safe but means
        # everybody is logged out whenever the server restarts - so set a fixed value in .env.
        secret = os.getenv("JWT_SECRET", "").strip()
        self.JWT_SECRET_IS_EPHEMERAL = len(secret) < 32
        self.JWT_SECRET = secrets.token_urlsafe(48) if self.JWT_SECRET_IS_EPHEMERAL else secret
        self.JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", str(60 * 24 * 7)))     # 7 days
        self.COOKIE_NAME = os.getenv("COOKIE_NAME", "repolens_token")
        self.COOKIE_SECURE = _bool(os.getenv("COOKIE_SECURE", "false"))                      # true when served over https
        self.CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173").split(",") if o.strip()]

        # --- GitHub OAuth (leave empty to hide the "Continue with GitHub" button) ---
        self.GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "").strip()
        self.GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "").strip()
        self.GITHUB_REDIRECT_URI = os.getenv("GITHUB_REDIRECT_URI", "http://localhost:3000/api/auth/github/callback").strip()

        # --- My Repositories (Sprint 2) ---
        # Where the extracted copies live. Nothing in this folder is ever executed or served to browsers.
        self.REPO_STORAGE_DIR = Path(os.getenv("REPO_STORAGE_DIR", str(ROOT_DIR / "data" / "repositories")))
        mb = 1024 * 1024
        self.MAX_UPLOAD_BYTES = int(float(os.getenv("MAX_UPLOAD_MB", "50")) * mb)           # size of the ZIP itself
        self.MAX_EXTRACTED_BYTES = int(float(os.getenv("MAX_EXTRACTED_MB", "250")) * mb)    # total size after unzipping
        self.MAX_FILE_BYTES = int(float(os.getenv("MAX_FILE_MB", "25")) * mb)               # one file (bigger ones are skipped)
        self.MAX_ARCHIVE_FILES = int(os.getenv("MAX_ARCHIVE_FILES", "20000"))               # entries in the ZIP
        self.MAX_COMPRESSION_RATIO = int(os.getenv("MAX_COMPRESSION_RATIO", "150"))         # zip-bomb guard
        self.MAX_REPOS_PER_USER = int(os.getenv("MAX_REPOS_PER_USER", "20"))
        self.MAX_GITHUB_REPO_BYTES = int(float(os.getenv("MAX_GITHUB_REPO_MB", "100")) * mb)  # size GitHub reports
        self.GITHUB_DOWNLOAD_TIMEOUT = int(os.getenv("GITHUB_DOWNLOAD_TIMEOUT", "120"))     # seconds, whole download
        self.STALE_PROCESSING_MINUTES = int(os.getenv("STALE_PROCESSING_MINUTES", "15"))
        # Scope requested when a user SIGNS IN with GitHub. `repo` lets RepoLens pull from and (on explicit request) push to
        # the user's repositories with the account they signed in with. Use "read:user user:email" to sign in without it.
        self.GITHUB_LOGIN_SCOPE = os.getenv("GITHUB_LOGIN_SCOPE", "read:user user:email repo").strip()
        self.MAX_PUSH_FILES = int(os.getenv("MAX_PUSH_FILES", "500"))                       # changed files per push
        # Optional Fernet key for the stored GitHub access token. Empty -> derived from JWT_SECRET.
        self.TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
        # Second OAuth callback (private-repository access). GitHub only accepts a redirect URI that sits under the
        # callback URL registered for the OAuth App, hence the path below GITHUB_REDIRECT_URI.
        self.GITHUB_CONNECT_REDIRECT_URI = os.getenv(
            "GITHUB_CONNECT_REDIRECT_URI", self.GITHUB_REDIRECT_URI.rstrip("/") + "/connect").strip()

        # --- Semantic search (Sprint 3) ---
        # EMBEDDING_BACKEND: "auto" uses Sentence Transformers when it is installed and otherwise falls back to a small
        # offline keyword-style embedder (so the app still runs); "sentence-transformers" insists on the real model;
        # "hashing" forces the offline fallback (tests, machines without PyTorch).
        self.EMBEDDING_BACKEND = os.getenv("EMBEDDING_BACKEND", "auto").strip().lower()
        self.EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2").strip()
        self.EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))
        self.VECTOR_BACKEND = os.getenv("VECTOR_BACKEND", "auto").strip().lower()          # auto | faiss | numpy
        self.SEMANTIC_INDEXING = _bool(os.getenv("SEMANTIC_INDEXING", "true"))             # index every import / update
        self.MAX_CHUNKS_PER_REPO = int(os.getenv("MAX_CHUNKS_PER_REPO", "20000"))
        self.MAX_INDEXED_FILE_BYTES = int(float(os.getenv("MAX_INDEXED_FILE_KB", "512")) * 1024)
        self.CHUNK_MAX_LINES = int(os.getenv("CHUNK_MAX_LINES", "80"))
        self.SEARCH_MIN_SCORE = float(os.getenv("SEARCH_MIN_SCORE", "0.15"))               # below this a hit is noise
        self.SEARCH_MAX_RESULTS = int(os.getenv("SEARCH_MAX_RESULTS", "50"))
        self.SEMANTIC_RECOMMENDATIONS = _bool(os.getenv("SEMANTIC_RECOMMENDATIONS", "true"))
        self.RELATED_CODE_ISSUES = int(os.getenv("RELATED_CODE_ISSUES", "5"))              # top issues that get "related code"
        self.RELATED_CODE_MIN_SCORE = float(os.getenv("RELATED_CODE_MIN_SCORE", "0.3"))

        # --- Agentic AI engine (Sprint 4) ---
        self.AGENTS_ENABLED = _bool(os.getenv("AGENTS_ENABLED", "true"))
        self.AGENT_MAX_ATTEMPTS = int(os.getenv("AGENT_MAX_ATTEMPTS", "3"))                # tries per node for transient errors
        self.AGENT_RETRY_SECONDS = float(os.getenv("AGENT_RETRY_SECONDS", "1.0"))          # first wait; doubles each retry
        self.AGENT_MAX_GITHUB_CALLS = int(os.getenv("AGENT_MAX_GITHUB_CALLS", "60"))       # GitHub requests per run (quota guard)
        self.AGENT_MAX_ACTIVE_RUNS = int(os.getenv("AGENT_MAX_ACTIVE_RUNS", "2"))          # running / waiting runs per user
        self.AGENT_MAX_RUNS_PER_USER = int(os.getenv("AGENT_MAX_RUNS_PER_USER", "50"))
        self.AGENT_MAX_CANDIDATES = int(os.getenv("AGENT_MAX_CANDIDATES", "5"))            # repositories offered for approval
        self.AGENT_MAX_SHORTLIST = int(os.getenv("AGENT_MAX_SHORTLIST", "6"))              # issues offered for approval
        self.AGENT_MAX_RESELECT = int(os.getenv("AGENT_MAX_RESELECT", "2"))                # re-pick an issue at most this often
        self.AGENT_MAX_DISCOVERY_ROUNDS = int(os.getenv("AGENT_MAX_DISCOVERY_ROUNDS", "2"))
        self.AGENT_MAX_PLAN_REVISIONS = int(os.getenv("AGENT_MAX_PLAN_REVISIONS", "2"))
        self.AGENT_MAX_FILES_FETCHED = int(os.getenv("AGENT_MAX_FILES_FETCHED", "6"))      # source files read per investigation
        self.AGENT_MAX_FILE_BYTES = int(os.getenv("AGENT_MAX_FILE_BYTES", "60000"))
        self.AGENT_LLM = _bool(os.getenv("AGENT_LLM", "true"))                             # use the optional LLM (LLM_ENABLED must be on too)

        # --- Repository assistant (Sprint 5) ---
        self.ASSISTANT_LLM = _bool(os.getenv("ASSISTANT_LLM", "true"))                    # use the optional LLM (LLM_ENABLED must be on too)
        self.ASSISTANT_MAX_SNIPPETS = int(os.getenv("ASSISTANT_MAX_SNIPPETS", "8"))        # code excerpts per answer
        self.ASSISTANT_HISTORY_MESSAGES = int(os.getenv("ASSISTANT_HISTORY_MESSAGES", "6"))  # earlier messages the model sees
        self.ASSISTANT_MAX_CONVERSATIONS = int(os.getenv("ASSISTANT_MAX_CONVERSATIONS", "30"))  # per repository

    @property
    def github_oauth_enabled(self) -> bool:
        return bool(self.GITHUB_CLIENT_ID and self.GITHUB_CLIENT_SECRET)

    @property
    def groq_configured(self) -> bool:
        return bool(self.GROQ_ENABLED and self.GROQ_API_KEY and self.GROQ_MODEL)


settings = Settings()
