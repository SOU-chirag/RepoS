"""Repository business logic. All `repositories` / `repository_files` database access lives here.

repositories collection
    _id, user_id (owner - EVERY query below filters on it), name, source ("zip" | "github"),
    status ("processing" | "ready" | "failed" | "deleting"), operation ("import" | "update" while processing),
    status_message (why it failed), last_error {message, at} (an UPDATE failed; the previous copy is still intact),
    version (1 after the first successful import, +1 per update), github {...no tokens...} (GitHub imports only),
    primary_language, languages[{name, files, bytes, percent}], frameworks[{name, kind, evidence[]}], manifests[],
    stats {file_count, total_bytes, archive_bytes, skipped[{reason, count}], stripped_root},
    created_at, updated_at, last_synced_at
repository_files collection (one document per stored file - deleted together with the repository)
    _id, repo_id, user_id, path, size, language

Life cycle:  processing -> ready   (success)
             processing -> failed  (first import failed)          |  an UPDATE that fails keeps status "ready"
             ready -> processing -> ready (re-upload / sync)         and records last_error
             any -> deleting -> (gone)
"""
import logging
import re
from datetime import timedelta
from typing import Optional

from bson import ObjectId
from pymongo import ReturnDocument

from ..config import settings
from ..store import to_oid, utcnow
from . import analyzer
from .github_import import GitHubImporter, RepoRef
from .github_push import GitHubPusher, auto_branch_name
from .storage import RepoStorage
from .upload import UploadError, safe_extract, validate_zip

log = logging.getLogger("repolens.repos")

# Collections that hold data belonging to ONE repository (keyed by `repo_id`). Deleting a repository removes all of
# them - add future per-repository collections (analysis results, embeddings ...) here.
ASSOCIATED_COLLECTIONS = ("repository_files", "code_chunks", "assistant_conversations")


class RepoError(Exception):
    def __init__(self, message: str, status_code: int = 400, extra: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


class RepositoryService:
    def __init__(self, db, storage: RepoStorage):
        self.db = db
        self.storage = storage

    @property
    def repos(self):
        return self.db.repositories

    # ================================================================ reads (always scoped to the owner)
    def list_for_user(self, user_id: str) -> list:
        return list(self.repos.find({"user_id": to_oid(user_id)}).sort("updated_at", -1))

    def count_for_user(self, user_id: str) -> int:
        return self.repos.count_documents({"user_id": to_oid(user_id)})

    def get_owned(self, user_id: str, repo_id: str) -> dict:
        """The repository, or RepoError 404. Someone else's repository looks exactly like a missing one."""
        try:
            doc = self.repos.find_one({"_id": to_oid(repo_id), "user_id": to_oid(user_id)})
        except ValueError:
            doc = None
        if doc is None:
            raise RepoError("Repository not found.", 404)
        return doc

    def files_page(self, user_id: str, repo_id: str, query: str = "", limit: int = 100, offset: int = 0) -> dict:
        repo = self.get_owned(user_id, repo_id)
        flt = {"repo_id": repo["_id"], "user_id": repo["user_id"]}
        if query:
            flt["path"] = {"$regex": re.escape(query), "$options": "i"}
        total = self.db.repository_files.count_documents(flt)
        rows = self.db.repository_files.find(flt, {"_id": 0, "path": 1, "size": 1, "language": 1}).sort("path", 1).skip(offset).limit(limit)
        return {"total": total, "files": list(rows), "limit": limit, "offset": offset}

    # ================================================================ creating
    def check_quota(self, user_id: str) -> None:
        if self.count_for_user(user_id) >= settings.MAX_REPOS_PER_USER:
            raise RepoError(f"You have reached the limit of {settings.MAX_REPOS_PER_USER} repositories. "
                            "Delete one to add another.", 409)

    def _new_doc(self, user_id: str, name: str, source: str, github: Optional[dict] = None) -> dict:
        now = utcnow()
        doc = {"user_id": to_oid(user_id), "name": name, "source": source, "status": "processing", "operation": "import",
               "status_message": None, "version": 0, "github": github, "primary_language": None, "languages": [],
               "frameworks": [], "manifests": [], "stats": {"file_count": 0, "total_bytes": 0, "archive_bytes": 0, "skipped": []},
               "created_at": now, "updated_at": now, "last_synced_at": None}
        doc["_id"] = self.repos.insert_one(doc).inserted_id
        return doc

    def create_for_upload(self, user_id: str, name: str) -> dict:
        self.check_quota(user_id)
        return self._new_doc(user_id, name, "zip")

    def create_for_github(self, user_id: str, info: dict, branch: Optional[str], access: str) -> dict:
        lower = info["full_name"].lower()
        existing = self.repos.find_one({"user_id": to_oid(user_id), "github.full_name_lower": lower}, {"_id": 1, "status": 1, "version": 1})
        if existing:
            if existing.get("status") == "failed" and existing.get("version", 0) == 0:
                self.delete(user_id, str(existing["_id"]))
            else:
                raise RepoError("You have already imported this repository. Use Sync on it to fetch the latest version.",
                                409, {"existing_id": str(existing["_id"])})
        self.check_quota(user_id)
        return self._new_doc(user_id, info["repo"], "github", self._github_block(info, branch, access))

    @staticmethod
    def _github_block(info: dict, branch: Optional[str], access: str, commit_sha: Optional[str] = None) -> dict:
        return {"owner": info["owner"], "repo": info["repo"], "full_name": info["full_name"],
                "full_name_lower": info["full_name"].lower(), "url": info["url"], "branch": branch or info["default_branch"],
                "default_branch": info["default_branch"], "private": info["private"], "description": info["description"],
                "stars": info["stars"], "commit_sha": commit_sha, "access": "public" if not info["private"] else access}

    # ================================================================ claiming (one operation at a time)
    def _idle_filter(self) -> dict:
        """Matches repositories that are neither being processed nor being pushed (a crashed job counts as idle after a while)."""
        cutoff = utcnow() - timedelta(minutes=settings.STALE_PROCESSING_MINUTES)
        return {"$and": [{"$or": [{"status": {"$ne": "processing"}}, {"updated_at": {"$lt": cutoff}}]},
                         {"$or": [{"push.status": {"$ne": "running"}}, {"push.at": {"$lt": cutoff}}]}]}

    def claim_for_update(self, user_id: str, repo_id: str, source: str) -> dict:
        """Atomically switch a READY (or failed / stuck) repository to 'processing' for a re-upload or sync."""
        repo = self.get_owned(user_id, repo_id)
        if repo["source"] != source:
            raise RepoError("This repository was added from a ZIP file. Re-upload a ZIP to update it." if repo["source"] == "zip"
                            else "This repository was imported from GitHub. Use Sync to update it.", 400)
        claimed = self.repos.find_one_and_update(
            {"_id": repo["_id"], "user_id": repo["user_id"], "status": {"$ne": "deleting"}, **self._idle_filter()},
            {"$set": {"status": "processing", "operation": "update", "status_message": None, "updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER)
        if claimed is None:
            raise RepoError("This repository is busy. Please wait until it has finished.", 409)
        return claimed

    def set_github_block(self, repo_id: ObjectId, info: dict, branch: Optional[str], access: str) -> None:
        block = self._github_block(info, branch, access)
        self.repos.update_one({"_id": repo_id}, {"$set": {"github": block}})

    # ================================================================ processing (runs in the background)
    def process_zip(self, user_id: str, repo_id: str, zip_path, archive_bytes: int) -> None:
        """Extract + analyse an uploaded ZIP (already validated). Deletes the temporary ZIP when done."""
        try:
            self._ingest(user_id, repo_id, lambda dest: safe_extract(zip_path, dest), archive_bytes, github_commit=None)
        finally:
            self.storage.discard_file(zip_path)

    def process_github(self, user_id: str, repo_id: str, importer: GitHubImporter) -> None:
        """Download the snapshot from GitHub (GET only), then extract + analyse it."""
        repo = self.repos.find_one({"_id": to_oid(repo_id), "user_id": to_oid(user_id)})
        if repo is None or not repo.get("github"):
            return
        gh = repo["github"]
        tmp = self.storage.new_incoming_file()
        try:
            try:
                commit = importer.resolve_commit(gh["owner"], gh["repo"], gh["branch"])
                size = importer.download_zip(gh["owner"], gh["repo"], gh["branch"], tmp)
                validate_zip(tmp)
            except UploadError as exc:
                self._fail(repo, exc.message)
                return
            except Exception:                                                # never leave the repo in 'processing'
                log.exception("GitHub import failed for %s", repo_id)
                self._fail(repo, "Something went wrong while importing from GitHub.")
                return
            self._ingest(user_id, repo_id, lambda dest: safe_extract(tmp, dest), size, github_commit=commit)
        finally:
            self.storage.discard_file(tmp)

    def _ingest(self, user_id: str, repo_id: str, extract, archive_bytes: int, github_commit: Optional[str]) -> None:
        repo = self.repos.find_one({"_id": to_oid(repo_id), "user_id": to_oid(user_id)})
        if repo is None or repo.get("status") == "deleting":
            return
        staging = None
        try:
            staging = self.storage.new_staging(user_id, repo_id)
            report = extract(staging)                                        # raises UploadError on anything unsafe
            analysis = analyzer.analyze_directory(staging)                   # read-only static analysis
            self.storage.promote(staging, user_id, repo_id)                  # new copy replaces the old one atomically
            staging = None
            self._store_success(repo, report, analysis, archive_bytes, github_commit)
        except UploadError as exc:
            self._discard(staging)
            self._fail(repo, exc.message)
        except Exception:
            log.exception("Processing repository %s failed", repo_id)
            self._discard(staging)
            self._fail(repo, "Something went wrong while processing this repository.")
            return
        self._index_semantic(user_id, repo_id)

    def _index_semantic(self, user_id: str, repo_id: str) -> None:
        """Sprint 3: build the semantic search index of the fresh copy. The repository is already 'ready' (files, languages
        and so on are usable); if indexing fails the failure is recorded on the repository and nothing else is affected."""
        if not settings.SEMANTIC_INDEXING:
            return
        try:
            from ..semantic.service import SemanticService                   # local import: avoids a circular import
            SemanticService(self.db, self.storage).index_repository(user_id, repo_id)
        except Exception:
            log.exception("Semantic indexing crashed for repository %s", repo_id)

    def _discard(self, staging) -> None:
        if staging is not None:
            try:
                self.storage.discard_staging(staging)
            except Exception:
                log.exception("Could not remove staging folder")

    def _store_success(self, repo: dict, report, analysis, archive_bytes: int, github_commit: Optional[str]) -> None:
        now = utcnow()
        files = self.db.repository_files
        files.delete_many({"repo_id": repo["_id"]})
        rows = [{"repo_id": repo["_id"], "user_id": repo["user_id"], "path": f["path"], "size": f["size"], "language": f["language"]}
                for f in analysis.files]
        for i in range(0, len(rows), 1000):
            files.insert_many(rows[i:i + 1000])
        update = {
            "status": "ready", "operation": None, "status_message": None, "updated_at": now, "last_synced_at": now,
            "primary_language": analysis.primary_language, "languages": analysis.languages,
            "frameworks": analysis.frameworks, "manifests": analysis.manifests,
            "stats": {"file_count": analysis.file_count, "total_bytes": analysis.total_bytes, "archive_bytes": archive_bytes,
                      "skipped": [{"reason": r, "count": c} for r, c in sorted(report.skipped.items())],
                      "stripped_root": report.stripped_root},
        }
        if github_commit:
            update["github.commit_sha"] = github_commit
        self.repos.update_one({"_id": repo["_id"]}, {"$set": update, "$unset": {"last_error": ""}, "$inc": {"version": 1}})

    def _fail(self, repo: dict, message: str) -> None:
        """First import failed -> 'failed'. A failed UPDATE leaves the previous copy in place and stays 'ready'."""
        try:
            had_copy = self.storage.has_copy(str(repo["user_id"]), str(repo["_id"])) and repo.get("version", 0) > 0
            if had_copy:
                change = {"status": "ready", "operation": None, "last_error": {"message": message, "at": utcnow()}}
            else:
                change = {"status": "failed", "operation": None, "status_message": message}
            change["updated_at"] = utcnow()
            self.repos.update_one({"_id": repo["_id"]}, {"$set": change})
        except Exception:
            log.exception("Could not record failure for repository %s", repo.get("_id"))

    # ================================================================ pushing to the user's GitHub (explicit action)
    def claim_push(self, user_id: str, repo_id: str, target_label: str) -> dict:
        cutoff = utcnow() - timedelta(minutes=settings.STALE_PROCESSING_MINUTES)
        claimed = self.repos.find_one_and_update(
            {"_id": to_oid(repo_id), "user_id": to_oid(user_id), "status": "ready", "version": {"$gt": 0},
             "$or": [{"push.status": {"$ne": "running"}}, {"push.at": {"$lt": cutoff}}]},
            {"$set": {"push": {"status": "running", "target": target_label, "message": None, "at": utcnow()}}},
            return_document=ReturnDocument.AFTER)
        if claimed is None:
            self.get_owned(user_id, repo_id)                                 # 404 for strangers
            raise RepoError("This repository is busy or not ready yet. Wait until it is ready, then push.", 409)
        return claimed

    def run_push(self, user_id: str, repo_id: str, pusher: GitHubPusher, plan: dict) -> None:
        """Background job: (optionally create the GitHub repo and) commit the RepoLens copy to GitHub."""
        repo = self.repos.find_one({"_id": to_oid(repo_id), "user_id": to_oid(user_id)})
        if repo is None:
            return
        label = plan.get("label", "")
        try:
            if plan.get("create"):
                made = pusher.create_repo(**plan["create"])
                plan.update(owner=made["owner"]["login"], repo=made["name"], default_branch=made.get("default_branch") or "main",
                            mode="existing_branch", base_branch=None)
                label = made["full_name"]
            current = self.storage.current_dir(user_id, repo_id)
            if not current.is_dir():
                raise RepoError("The stored copy is missing, so there is nothing to push.", 409)
            base = plan.get("base_branch") or plan["default_branch"]
            new_branch = (plan.get("new_branch") or auto_branch_name()) if plan["mode"] == "new_branch" else None
            message = plan.get("message") or f"Update from RepoLens (version {repo.get('version', 1)})"
            result = pusher.push(plan["owner"], plan["repo"], current, base_branch=base, new_branch=new_branch,
                                 message=message, delete_removed=bool(plan.get("delete_removed")))
            record = {"status": "done", "target": label or f"{plan['owner']}/{plan['repo']}", "at": utcnow(),
                      "message": "Nothing to push: GitHub already has the same files." if result["nothing_to_push"] else None,
                      **{k: result.get(k) for k in ("branch", "branch_url", "url", "commit_sha", "changed", "deleted", "excluded")}}
            update = {"push": record}
            gh = repo.get("github")
            if (gh and not result["nothing_to_push"] and new_branch is None and result["branch"] == gh.get("branch")
                    and f"{plan['owner']}/{plan['repo']}".lower() == gh["full_name"].lower()):
                update["github.commit_sha"] = result["commit_sha"]           # RepoLens copy and GitHub branch are in step again
            self.repos.update_one({"_id": repo["_id"]}, {"$set": update})
        except (UploadError, RepoError) as exc:
            self._push_failed(repo, label, exc.message)
        except Exception:
            log.exception("Push of repository %s failed", repo_id)
            self._push_failed(repo, label, "Something went wrong while pushing to GitHub. Nothing was changed on the branch.")

    def _push_failed(self, repo: dict, label: str, message: str) -> None:
        try:
            self.repos.update_one({"_id": repo["_id"]}, {"$set": {"push": {"status": "failed", "target": label, "message": message, "at": utcnow()}}})
        except Exception:
            log.exception("Could not record push failure")

    # ================================================================ deleting
    def delete(self, user_id: str, repo_id: str) -> dict:
        """Remove the RepoLens copy and everything associated with it. The GitHub original is never contacted."""
        repo = self.get_owned(user_id, repo_id)
        claimed = self.repos.find_one_and_update(
            {"_id": repo["_id"], "user_id": repo["user_id"], **self._idle_filter()},
            {"$set": {"status": "deleting", "updated_at": utcnow()}}, return_document=ReturnDocument.AFTER)
        if claimed is None:
            raise RepoError("This repository is busy (processing or pushing). Try again in a moment.", 409)
        uid, rid = str(repo["user_id"]), str(repo["_id"])
        try:
            self.storage.delete_repo(uid, rid)                               # files first: if this fails, the record stays and delete can be retried
        except Exception:
            log.exception("Could not delete files of repository %s", rid)
            raise RepoError("The stored files could not be removed. Nothing else was deleted - please try again.", 500)
        removed = {}
        for name in ASSOCIATED_COLLECTIONS:
            removed[name] = self.db[name].delete_many({"repo_id": repo["_id"]}).deleted_count
        self.repos.delete_one({"_id": repo["_id"], "user_id": repo["user_id"]})
        try:
            from ..semantic.service import INDEX_CACHE
            INDEX_CACHE.forget_repo(rid)
        except Exception:
            pass
        return {"deleted": True, "id": rid, "name": repo.get("name"), "removed": removed}

    # ================================================================ maintenance
    def recover_interrupted(self) -> int:
        """At start-up: anything still 'processing' was cut off by a restart. Make it usable (or deletable) again."""
        count = 0
        for repo in list(self.repos.find({"status": "processing"})):
            self._fail(repo, "The server restarted while this repository was being processed. Please upload or sync it again.")
            count += 1
        for repo in list(self.repos.find({"semantic.status": "indexing"})):
            self.repos.update_one({"_id": repo["_id"]}, {"$set": {"semantic.status": "failed", "semantic.message":
                                  "The server restarted while the search index was being built. Click Re-index.", "semantic.at": utcnow()}})
            count += 1
        for repo in list(self.repos.find({"push.status": "running"})):
            self._push_failed(repo, repo["push"].get("target", ""), "The server restarted during the push. Check the branch on GitHub, then push again.")
            count += 1
        return count
