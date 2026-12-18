"""GET /api/search/code - search the logged-in user's own repositories by meaning.

Query parameters:  q (required) | repo (repeatable repository id; default: all ready repositories) | language |
                   file (path contains this text; * and ? are wildcards) | kind (function, method, class, module, snippet) |
                   limit (1-50, default 10)
Every repository is looked up with the user's id, so someone else's repository id answers 404, exactly like the
repositories API.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from .. import database
from ..auth.security import get_current_user
from ..config import settings
from ..repositories.routes import get_service
from ..repositories.service import RepositoryService
from . import embeddings
from .chunker import KINDS
from .service import SemanticError, SemanticService

router = APIRouter(prefix="/api/search", tags=["search"])


def get_semantic(service: RepositoryService = Depends(get_service)) -> SemanticService:
    return SemanticService(service.db, service.storage)


def register_handlers(app) -> None:
    @app.exception_handler(SemanticError)
    async def semantic_error(request: Request, exc: SemanticError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.exception_handler(embeddings.EmbeddingUnavailable)
    async def embedding_error(request: Request, exc: embeddings.EmbeddingUnavailable):
        return JSONResponse(status_code=503, content={"detail": str(exc)})


@router.get("/code")
def search_code(q: str = Query(..., max_length=300), repo: Optional[List[str]] = Query(default=None, max_length=20),
                language: Optional[str] = Query(default=None, max_length=40), file: Optional[str] = Query(default=None, max_length=100),
                kind: Optional[str] = Query(default=None, max_length=20),
                limit: int = Query(10, ge=1, le=50), user: dict = Depends(get_current_user),
                semantic: SemanticService = Depends(get_semantic)):
    if kind and kind not in KINDS:
        raise SemanticError(f"kind must be one of: {', '.join(KINDS)}.", 422)
    return semantic.search(str(user["_id"]), q, repo_ids=repo, language=(language or "").strip() or None,
                           file=file, kind=kind or None, limit=limit)


@router.get("/info")
def search_info(user: dict = Depends(get_current_user)):
    """Which embedding backend is active (the UI explains it when only the offline fallback is available)."""
    try:
        embedder = embeddings.get_embedder()
    except embeddings.EmbeddingUnavailable as exc:
        return {"available": False, "message": str(exc)}
    return {"available": True, "backend": embedder.name, "model": embedder.model, "semantic": embedder.is_semantic,
            "kinds": list(KINDS), "max_results": settings.SEARCH_MAX_RESULTS}
