"""/api/repositories - the "My Repositories" REST API.

Every route needs a logged-in user (`get_current_user`) and every service call is scoped to that user's id, so a user can
only ever see, update or delete their OWN repositories; anyone else's id answers "404 Repository not found".

Uploaded or imported code is never executed: the routes only validate, copy, analyse (static) and delete.
"""
import zipfile
import os
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pathlib import PurePath
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse

from .. import database
from ..auth.security import get_current_user, get_user_service
from ..config import settings
from ..user_service import UserService
from . import github_connect
from .github_import import GitHubImporter, RepoRef, parse_github_url
from .github_push import GitHubPusher
from .schemas import GitHubImportInput, GitHubSyncInput, PushInput, clean_repo_name, to_public_repo
from .service import RepoError, RepositoryService
from .storage import RepoStorage
from .upload import UploadError, check_filename, save_upload, validate_zip

router = APIRouter(prefix="/api/repositories", tags=["repositories"])
MB = 1024 * 1024


# ---------------------------------------------------------------- dependencies
def get_service() -> RepositoryService:
    return RepositoryService(database.get_db(), RepoStorage(settings.REPO_STORAGE_DIR))


def build_importer(user: dict, pat: Optional[str]) -> GitHubImporter:
    """Which GitHub credential may this import use? A token pasted by the user wins, then their connected account."""
    if pat:
        return GitHubImporter(pat, "pat")
    token = github_connect.user_token(user)
    return GitHubImporter(token, "oauth") if token else GitHubImporter(None, "none")


def _uid(user: dict) -> str:
    return str(user["_id"])


def _limits() -> dict:
    return {"max_push_files": settings.MAX_PUSH_FILES, "max_archive_files": settings.MAX_ARCHIVE_FILES, "max_upload_mb": settings.MAX_UPLOAD_BYTES // MB, "max_unpacked_mb": settings.MAX_EXTRACTED_BYTES // MB,
            "max_file_mb": settings.MAX_FILE_BYTES // MB, "max_repositories": settings.MAX_REPOS_PER_USER,
            "max_github_repo_mb": settings.MAX_GITHUB_REPO_BYTES // MB}


# ---------------------------------------------------------------- error handling + size guard (registered in main.py)
def register_handlers(app) -> None:
    @app.exception_handler(RepoError)
    async def repo_error(request: Request, exc: RepoError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, **exc.extra})

    @app.exception_handler(UploadError)
    async def upload_error(request: Request, exc: UploadError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.middleware("http")
    async def limit_request_size(request: Request, call_next):
        """Turn away oversized bodies from the Content-Length header, before they are read and spooled to disk."""
        path = request.url.path
        if request.method in ("POST", "PUT", "PATCH") and path.startswith("/api/repositories"):
            is_zip = path.endswith("/upload") or path.endswith("/reupload")
            limit = settings.MAX_UPLOAD_BYTES + MB if is_zip else 64 * 1024
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > limit:
                detail = (f"The file is too large. The limit is {settings.MAX_UPLOAD_BYTES // MB} MB." if is_zip
                          else "The request is too large.")
                return JSONResponse(status_code=413, content={"detail": detail})
        return await call_next(request)


# ---------------------------------------------------------------- GitHub connection (declared before /{repo_id})
@router.get("/github/connection")
def get_connection(user: dict = Depends(get_current_user)):
    return github_connect.connection_summary(user)


@router.post("/github/check")
def check_github(payload: GitHubSyncInput, user: dict = Depends(get_current_user)):
    """Read only. Never fall back to a server token to identify a user."""
    importer = build_importer(user, payload.token)
    if not importer.token:
        raise RepoError("Enter a personal token or connect GitHub first.", 400)
    account = importer._api_get("/user")
    importer._raise_for(account)
    try:
        login = account.json()["login"]
    except (ValueError, KeyError, TypeError):
        raise RepoError("GitHub returned an invalid account response.", 502)
    rows = importer.list_user_repos()
    return JSONResponse({"login": login, "repositories": [
        {"name": row["full_name"], "writable": row["can_push"]} for row in rows
    ]}, headers={"Cache-Control":"no-store"})


@router.delete("/github/connection")
def disconnect_github(user: dict = Depends(get_current_user), users: UserService = Depends(get_user_service)):
    """Forget the stored GitHub token. Imported repositories stay; nothing is changed on GitHub."""
    users.clear_github_connection(user["_id"])
    return {"connected": False}


@router.get("/github/repos")
def my_github_repositories(page: int = Query(1, ge=1, le=10), user: dict = Depends(get_current_user),
                           service: RepositoryService = Depends(get_service)):
    """The repositories on the user's own GitHub account (and ones they collaborate on), for the "pick one" list."""
    token = github_connect.user_token(user)
    if not token:
        raise RepoError("Sign in with GitHub (or connect your GitHub account) to see your GitHub repositories.", 400)
    rows = GitHubImporter(token, "oauth").list_user_repos(page)
    taken = {(d.get("github") or {}).get("full_name_lower") for d in service.list_for_user(_uid(user)) if d.get("github")}
    for row in rows:
        row["already_imported"] = row["full_name"].lower() in taken
    return {"repositories": rows, "page": page, "has_more": len(rows) == 100}


# ---------------------------------------------------------------- list / view
@router.get("")
def list_repositories(user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    return {"repositories": [to_public_repo(d) for d in service.list_for_user(_uid(user))],
            "limits": _limits(), "github": github_connect.connection_summary(user)}


@router.get("/{repo_id}")
def get_repository(repo_id: str, user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    return {"repository": to_public_repo(service.get_owned(_uid(user), repo_id))}


@router.get("/{repo_id}/files")
def list_files(repo_id: str, q: str = Query("", max_length=100), limit: int = Query(100, ge=1, le=500),
               offset: int = Query(0, ge=0), user: dict = Depends(get_current_user),
               service: RepositoryService = Depends(get_service)):
    return service.files_page(_uid(user), repo_id, q.strip(), limit, offset)


# ---------------------------------------------------------------- ZIP upload / re-upload
def _receive_zip(file: UploadFile, service: RepositoryService):
    """Validate the filename, copy the upload to a private temp file within the size limit, check it is a sane ZIP."""
    check_filename(file.filename or "")
    tmp = service.storage.new_incoming_file()
    try:
        size = save_upload(file.file, tmp)
        validate_zip(tmp)
    except BaseException:
        service.storage.discard_file(tmp)
        raise
    return tmp, size


@router.post("/upload", status_code=202)
def upload_repository(background: BackgroundTasks, file: UploadFile = File(...), name: str = Form(""),
                      user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    uid = _uid(user)
    service.check_quota(uid)                                   # before accepting a big upload
    tmp, size = _receive_zip(file, service)
    try:
        stem = PurePath(os.path.basename((file.filename or "").replace("\\", "/"))).stem
        doc = service.create_for_upload(uid, clean_repo_name(name or stem))
    except BaseException:
        service.storage.discard_file(tmp)
        raise
    background.add_task(service.process_zip, uid, str(doc["_id"]), tmp, size)
    return {"repository": to_public_repo(doc)}


@router.post("/{repo_id}/reupload", status_code=202)
def reupload_repository(repo_id: str, background: BackgroundTasks, file: UploadFile = File(...),
                        user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    """Replace the stored copy with a new ZIP. The old copy stays until the new one is fully processed."""
    uid = _uid(user)
    service.get_owned(uid, repo_id)                            # 404 for strangers before anything is read
    tmp, size = _receive_zip(file, service)
    try:
        doc = service.claim_for_update(uid, repo_id, "zip")
    except BaseException:
        service.storage.discard_file(tmp)
        raise
    background.add_task(service.process_zip, uid, repo_id, tmp, size)
    return {"repository": to_public_repo(doc)}


# ---------------------------------------------------------------- GitHub import / sync
@router.post("/import", status_code=202)
def import_from_github(payload: GitHubImportInput, background: BackgroundTasks, user: dict = Depends(get_current_user),
                       service: RepositoryService = Depends(get_service)):
    uid = _uid(user)
    service.check_quota(uid)
    ref = parse_github_url(payload.url)
    branch = payload.branch or ref.branch
    importer = build_importer(user, payload.token)
    info = importer.fetch_repo_info(ref)                       # GET only: also proves the user may read the repository
    doc = service.create_for_github(uid, info, branch, importer.token_source)
    background.add_task(service.process_github, uid, str(doc["_id"]), importer)
    return {"repository": to_public_repo(doc)}


@router.post("/{repo_id}/sync", status_code=202)
def sync_from_github(repo_id: str, background: BackgroundTasks, payload: GitHubSyncInput = Body(default_factory=GitHubSyncInput),
                     user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    """Fetch the latest snapshot of the GitHub repository again (a fresh download; GitHub is only read)."""
    uid = _uid(user)
    repo = service.get_owned(uid, repo_id)
    if repo["source"] != "github":
        raise RepoError("This repository was added from a ZIP file. Re-upload a ZIP to update it.", 400)
    gh = repo["github"]
    importer = build_importer(user, payload.token)
    info = importer.fetch_repo_info(RepoRef(gh["owner"], gh["repo"]))
    doc = service.claim_for_update(uid, repo_id, "github")
    service.set_github_block(doc["_id"], info, payload.branch or gh["branch"], importer.token_source)
    background.add_task(service.process_github, uid, repo_id, importer)
    return {"repository": to_public_repo(service.get_owned(uid, repo_id))}


# ---------------------------------------------------------------- semantic search index (Sprint 3)
@router.post("/{repo_id}/reindex", status_code=202)
def reindex_repository(repo_id: str, background: BackgroundTasks, user: dict = Depends(get_current_user),
                       service: RepositoryService = Depends(get_service)):
    """(Re)build the semantic search index of the stored copy. Needed for repositories added before Sprint 3, after a
    failed build, or after the embedding model was changed in .env."""
    from ..semantic.service import SemanticService
    uid = _uid(user)
    semantic = SemanticService(service.db, service.storage)
    doc = semantic.claim_index(uid, repo_id)
    background.add_task(semantic.index_repository, uid, repo_id)
    return {"repository": to_public_repo(doc)}


# ---------------------------------------------------------------- push to the user's GitHub (the only write to GitHub)
@router.post("/{repo_id}/push", status_code=202)
def push_to_github(repo_id: str, payload: PushInput, background: BackgroundTasks, user: dict = Depends(get_current_user),
                   service: RepositoryService = Depends(get_service)):
    """Commit the RepoLens copy to the user's own GitHub repository. Only runs when the user explicitly confirms."""
    uid = _uid(user)
    repo = service.get_owned(uid, repo_id)
    if not payload.confirm:
        raise RepoError("Please confirm that you want RepoLens to write to your GitHub repository.", 400)
    token = payload.token or github_connect.user_token(user)
    if not token:
        raise RepoError("Sign in with GitHub (or connect your GitHub account, or paste a token) so RepoLens may write to your repository.", 400)
    pusher = GitHubPusher(token)
    plan = {"mode": payload.mode, "base_branch": payload.base_branch, "new_branch": payload.new_branch,
            "message": payload.message, "delete_removed": payload.delete_removed}
    if payload.create:
        plan["create"] = {"name": payload.create.name, "private": payload.create.private, "description": payload.create.description}
        label = f"new repository {payload.create.name}"
    else:
        target = payload.target or (repo.get("github") or {}).get("full_name")
        if not target:
            raise RepoError("Choose which GitHub repository to push to, or create a new one.", 400)
        ref = parse_github_url(target)
        info = pusher.get_repo(ref.owner, ref.repo)               # checks write permission before anything is claimed
        plan.update(owner=info["owner"]["login"], repo=info["name"], default_branch=info.get("default_branch") or "main")
        label = info["full_name"]
    plan["label"] = label
    doc = service.claim_push(uid, repo_id, label)
    background.add_task(service.run_push, uid, repo_id, pusher, plan)
    return {"repository": to_public_repo(doc)}


# ---------------------------------------------------------------- delete
@router.delete("/{repo_id}")
def delete_repository(repo_id: str, user: dict = Depends(get_current_user), service: RepositoryService = Depends(get_service)):
    """Deletes the RepoLens copy, its file index and every other record tied to it. GitHub is not contacted."""
    return service.delete(_uid(user), repo_id)


@router.get("/{repo_id}/download")
def download_snapshot(repo_id: str, user: dict = Depends(get_current_user),
                      service: RepositoryService = Depends(get_service)):
    """Export only the signed-in owner's current processed copy."""
    uid = _uid(user)
    repo = service.get_owned(uid, repo_id)
    if repo["status"] != "ready":
        raise RepoError("Wait for the repository to finish processing.", 409)
    root = service.storage.current_dir(uid, repo_id)
    if not root.is_dir() or root.is_symlink():
        raise RepoError("Repository files unavailable.", 404)
    tmp = service.storage.new_incoming_file()
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in root.rglob("*"):
                if path.is_symlink() or not path.is_file() or root.resolve() not in path.resolve().parents:
                    continue
                archive.write(path, "project/" + path.relative_to(root).as_posix())
        latest = service.get_owned(uid, repo_id)
        if latest["status"] != "ready" or latest["version"] != repo["version"]:
            raise RepoError("Snapshot changed. Retry the download.", 409)
        return FileResponse(tmp, filename=f"repolens-{repo_id}.zip", media_type="application/zip",
                            headers={"Cache-Control":"private, no-store"},
                            background=BackgroundTask(service.storage.discard_file, tmp))
    except BaseException:
        service.storage.discard_file(tmp)
        raise
