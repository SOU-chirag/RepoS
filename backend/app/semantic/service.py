"""Semantic code search: build the index of a repository, search it, and find code related to an issue.

Data model (see docs/data_dictionary.md)
  code_chunks collection   one document per chunk: repo_id, user_id, generation, chunk_id, path, language, kind, name,
                           qualified_name, signature, docstring, start_line, end_line, code, truncated
  repositories.semantic    {status: indexing|ready|failed, backend, model, dim, format, generation, chunks, files,
                            indexed_version, indexed_at, skipped[], capped, message, at}
  <repo_dir>/semantic/     index.faiss (or vectors.npy) + meta.json   - vector number i == chunk_id i

A build never touches the live index until it is complete: chunks are written under a NEW `generation`, the index folder is
swapped in atomically, and only then is the repository record switched over and the old generation deleted. A search that
races with a rebuild therefore sees either the old index with the old chunks or the new index with the new chunks.

Everything here is scoped to the owning user. Repository files are only ever READ AS TEXT - nothing is imported or executed.
"""
import logging
import re
import threading
import time
import uuid
from collections import OrderedDict
from datetime import timedelta
from typing import Dict, List, Optional

import numpy as np

from ..config import settings
from ..repositories import analyzer
from ..repositories.storage import RepoStorage
from ..store import to_oid, utcnow
from . import embeddings, vector_index
from .chunker import chunk_source, looks_binary, looks_generated
from .text import tokens

log = logging.getLogger("repolens.semantic")

LEXICAL_WEIGHT = 0.10                     # bonus for words of the query that also appear in a chunk's name / path / docs
MAX_QUERY_CHARS = 300
_ENCODE_CHUNK = 256


class SemanticError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------- small in-memory cache of loaded indexes
class _IndexCache:
    def __init__(self, size: int = 5):
        self.size, self._items, self._lock = size, OrderedDict(), threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        return None

    def put(self, key, value):
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)

    def forget_repo(self, repo_id: str):
        with self._lock:
            for key in [k for k in self._items if k[0] == repo_id]:
                del self._items[key]


INDEX_CACHE = _IndexCache()


def path_filter(pattern: str) -> Optional[dict]:
    """A user-typed file filter -> MongoDB condition. Plain text = case-insensitive 'contains'; * and ? are wildcards.
    Nothing the user types is ever used as a regular expression itself (it is escaped), so it cannot be abused."""
    pattern = (pattern or "").strip()
    if not pattern:
        return None
    if pattern.count("*") + pattern.count("?") > 3:
        raise SemanticError("Use at most three wildcards (* or ?) in the file filter.", 422)
    if "*" in pattern or "?" in pattern:
        body = "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern)
        regex = "^" + body + "$" if "/" in pattern else "(^|/)" + body + "$"
    else:
        regex = re.escape(pattern)
    return {"$regex": regex, "$options": "i"}


def _keyword_overlap(query_tokens: set, chunk: dict) -> float:
    if not query_tokens:
        return 0.0
    have = set(tokens(" ".join([chunk.get("qualified_name", ""), chunk.get("path", ""), chunk.get("docstring", "")[:300],
                                chunk.get("signature", "")])))
    return len(query_tokens & have) / len(query_tokens)


class SemanticService:
    def __init__(self, db, storage: RepoStorage):
        self.db = db
        self.storage = storage

    @property
    def repos(self):
        return self.db.repositories

    # ================================================================ building the index
    def claim_index(self, user_id: str, repo_id: str) -> dict:
        """Atomically mark a READY repository as 'being indexed'. 404 for strangers, 409 when busy or not ready."""
        from pymongo import ReturnDocument
        from ..repositories.service import RepoError, RepositoryService     # local import: service.py imports this module
        RepositoryService(self.db, self.storage).get_owned(user_id, repo_id)
        cutoff = utcnow() - timedelta(minutes=settings.STALE_PROCESSING_MINUTES)
        claimed = self.repos.find_one_and_update(
            {"_id": to_oid(repo_id), "user_id": to_oid(user_id), "status": "ready", "version": {"$gt": 0},
             "$or": [{"semantic.status": {"$ne": "indexing"}}, {"semantic.at": {"$lt": cutoff}}]},
            {"$set": {"semantic.status": "indexing", "semantic.message": None, "semantic.at": utcnow()}},
            return_document=ReturnDocument.AFTER)
        if claimed is None:
            raise RepoError("This repository is busy or not ready yet. Wait until it is ready, then index it.", 409)
        return claimed

    def index_repository(self, user_id: str, repo_id: str) -> None:
        """Background job. Never raises: a failure is recorded on the repository and the repository itself stays usable."""
        repo = self.repos.find_one({"_id": to_oid(repo_id), "user_id": to_oid(user_id)})
        if repo is None or repo.get("status") != "ready":
            return
        version = repo.get("version", 0)
        self.repos.update_one({"_id": repo["_id"], "version": version},
                              {"$set": {"semantic.status": "indexing", "semantic.message": None, "semantic.at": utcnow()}})
        staging = None
        generation = uuid.uuid4().hex[:16]
        try:
            embedder = embeddings.get_embedder()
            chunks, files_indexed, skipped, capped = self._collect_chunks(repo)
            if chunks:
                vectors = self._encode([c.text for c in chunks], embedder)
            else:
                vectors = np.zeros((0, 1), dtype=np.float32)
            dim = int(vectors.shape[1]) if len(chunks) else 1
            index = vector_index.new_index(dim)
            if len(chunks):
                index.add(vectors)
            staging = self.storage.new_semantic_staging(user_id, repo_id)
            index.save(staging)
            meta = {"backend": embedder.name, "model": embedder.model, "dim": dim, "format": index.format,
                    "generation": generation, "chunks": len(chunks), "version": version}
            vector_index.write_meta(staging, meta)

            if self.repos.find_one({"_id": repo["_id"], "version": version, "status": "ready"}, {"_id": 1}) is None:
                self.storage.discard_staging(staging)                  # the repository changed meanwhile; the next build wins
                staging = None
                if not settings.SEMANTIC_INDEXING:                     # nobody else will rebuild it automatically
                    self._index_failed(repo, "The repository changed while it was being indexed. Index it again.", None)
                return
            self._write_chunks(repo, chunks, generation)
            self.storage.promote_semantic(staging, user_id, repo_id)
            staging = None
            record = {"status": "ready", "backend": embedder.name, "model": embedder.model, "dim": dim, "format": index.format,
                      "generation": generation, "chunks": len(chunks), "files": files_indexed, "indexed_version": version,
                      "indexed_at": utcnow(), "skipped": skipped, "capped": capped, "message": None, "at": utcnow()}
            self.repos.update_one({"_id": repo["_id"]}, {"$set": {"semantic": record}})
            self.db.code_chunks.delete_many({"repo_id": repo["_id"], "generation": {"$ne": generation}})
            INDEX_CACHE.forget_repo(repo_id)
        except embeddings.EmbeddingUnavailable as exc:
            self._index_failed(repo, str(exc), staging)
        except vector_index.IndexUnavailable as exc:
            self._index_failed(repo, str(exc), staging)
        except Exception:
            log.exception("Semantic indexing of repository %s failed", repo_id)
            self._index_failed(repo, "Something went wrong while building the search index. Try 'Re-index' again.", staging)

    def _index_failed(self, repo: dict, message: str, staging) -> None:
        try:
            if staging is not None:
                self.storage.discard_staging(staging)
            self.repos.update_one({"_id": repo["_id"]}, {"$set": {"semantic.status": "failed", "semantic.message": message,
                                                                  "semantic.at": utcnow()}})
        except Exception:
            log.exception("Could not record indexing failure for %s", repo.get("_id"))

    @staticmethod
    def _encode(texts: List[str], embedder) -> np.ndarray:
        parts = [embedder.encode(texts[i:i + _ENCODE_CHUNK]) for i in range(0, len(texts), _ENCODE_CHUNK)]
        return np.vstack(parts).astype(np.float32)

    def _collect_chunks(self, repo: dict):
        """Read the repository's files from disk (as text) and cut them into chunks."""
        uid, rid = str(repo["user_id"]), str(repo["_id"])
        root = self.storage.current_dir(uid, rid).resolve()
        if not root.is_dir():
            raise SemanticError("The stored copy of this repository is missing.", 409)
        wanted = analyzer.indexable_languages()
        rows = self.db.repository_files.find({"repo_id": repo["_id"], "user_id": repo["user_id"]},
                                             {"_id": 0, "path": 1, "size": 1, "language": 1}).sort("path", 1)
        chunks, skipped, files_indexed, capped = [], {}, 0, False

        def skip(reason):
            skipped[reason] = skipped.get(reason, 0) + 1

        for row in rows:
            if row.get("language") not in wanted:
                continue
            if row["size"] > settings.MAX_INDEXED_FILE_BYTES:
                skip("too large")
                continue
            target = (root / row["path"])
            try:
                resolved = target.resolve()
                if root not in resolved.parents or target.is_symlink() or not resolved.is_file():
                    skip("not a regular file")
                    continue
                data = resolved.read_bytes()[: settings.MAX_INDEXED_FILE_BYTES + 1]
            except OSError:
                skip("unreadable")
                continue
            if looks_binary(data[:4096]):
                skip("binary")
                continue
            source = data.decode("utf-8", "replace")
            if looks_generated(source, row["path"]):
                skip("minified or generated")
                continue
            file_chunks = chunk_source(row["path"], row["language"], source, settings.CHUNK_MAX_LINES)
            if not file_chunks:
                continue
            if len(chunks) + len(file_chunks) > settings.MAX_CHUNKS_PER_REPO:
                file_chunks = file_chunks[: max(0, settings.MAX_CHUNKS_PER_REPO - len(chunks))]
                capped = True
            chunks.extend(file_chunks)
            files_indexed += 1
            if capped:
                break
        return chunks, files_indexed, [{"reason": r, "count": c} for r, c in sorted(skipped.items())], capped

    def _write_chunks(self, repo: dict, chunks, generation: str) -> None:
        docs = [{"repo_id": repo["_id"], "user_id": repo["user_id"], "generation": generation, "chunk_id": i, "path": c.path,
                 "language": c.language, "kind": c.kind, "name": c.name, "qualified_name": c.qualified_name,
                 "signature": c.signature, "docstring": c.docstring[:500], "start_line": c.start_line, "end_line": c.end_line,
                 "code": c.code, "truncated": c.truncated} for i, c in enumerate(chunks)]
        for i in range(0, len(docs), 1000):
            self.db.code_chunks.insert_many(docs[i:i + 1000])

    # ================================================================ searching
    def _load_index(self, repo: dict, sem: dict):
        key = (str(repo["_id"]), sem["generation"])
        cached = INDEX_CACHE.get(key)
        if cached is not None:
            return cached
        directory = self.storage.semantic_dir(str(repo["user_id"]), str(repo["_id"]))
        meta = vector_index.read_meta(directory)
        if not meta or meta.get("generation") != sem["generation"]:
            raise vector_index.IndexUnavailable("The search index of this repository is missing. Re-index it.")
        index = vector_index.load_index(directory, meta["format"], meta["dim"])
        INDEX_CACHE.put(key, index)
        return index

    def usable_repos(self, user_id: str, repo_ids: Optional[List[str]] = None):
        """(repos to search, notes about repositories that cannot be searched). Strangers' ids -> 404 via get_owned."""
        from ..repositories.service import RepositoryService
        owner = RepositoryService(self.db, self.storage)
        if repo_ids:
            repos = [owner.get_owned(user_id, rid) for rid in dict.fromkeys(repo_ids)]
        else:
            repos = [r for r in owner.list_for_user(user_id) if r.get("status") == "ready"]
        return repos

    def search(self, user_id: str, query: str, repo_ids: Optional[List[str]] = None, language: Optional[str] = None,
               file: Optional[str] = None, kind: Optional[str] = None, limit: int = 10) -> dict:
        started = time.perf_counter()
        query = (query or "").strip()
        if not query:
            raise SemanticError("Type what you are looking for.", 422)
        if len(query) > MAX_QUERY_CHARS:
            raise SemanticError(f"The search text is too long (maximum {MAX_QUERY_CHARS} characters).", 422)
        limit = max(1, min(int(limit), settings.SEARCH_MAX_RESULTS))
        repos = self.usable_repos(user_id, repo_ids)
        embedder = embeddings.get_embedder()
        searchable, notes = self._partition(repos, embedder)
        hits = []
        total_chunks = 0
        if searchable:
            try:
                qvec = embedder.encode([query])[0]
            except embeddings.EmbeddingUnavailable as exc:
                raise SemanticError(str(exc), 503)
            for repo in searchable:
                found, n = self._search_repo(repo, qvec, query, language, file, kind, limit)
                hits.extend(found)
                total_chunks += n
        hits.sort(key=lambda h: -h["score"])
        return {"query": query, "results": hits[:limit], "total_found": len(hits),
                "searched": {"repositories": len(searchable), "chunks": total_chunks},
                "not_searched": notes, "backend": {"name": embedder.name, "model": embedder.model, "semantic": embedder.is_semantic},
                "took_ms": int((time.perf_counter() - started) * 1000)}

    @staticmethod
    def _partition(repos, embedder):
        searchable, notes = [], []
        for repo in repos:
            sem = repo.get("semantic") or {}
            ref = {"id": str(repo["_id"]), "name": repo.get("name", "")}
            if repo.get("status") != "ready":
                notes.append({**ref, "reason": "still being processed"})
            elif sem.get("status") == "indexing":
                notes.append({**ref, "reason": "the search index is being built"})
            elif sem.get("status") == "failed":
                notes.append({**ref, "reason": sem.get("message") or "indexing failed"})
            elif sem.get("status") != "ready":
                notes.append({**ref, "reason": "not indexed yet"})
            elif (sem.get("backend"), sem.get("model")) != (embedder.name, embedder.model):
                notes.append({**ref, "reason": "indexed with a different embedding model - re-index it"})
            else:
                searchable.append(repo)
        return searchable, notes

    def _allowed_ids(self, repo: dict, generation: str, language, file, kind) -> Optional[np.ndarray]:
        flt = {"repo_id": repo["_id"], "generation": generation}
        if language:
            flt["language"] = language
        if kind:
            flt["kind"] = kind
        pattern = path_filter(file)
        if pattern:
            flt["path"] = pattern
        if len(flt) == 2:
            return None
        return np.array([d["chunk_id"] for d in self.db.code_chunks.find(flt, {"_id": 0, "chunk_id": 1})], dtype=np.int64)

    def _search_repo(self, repo: dict, qvec: np.ndarray, query: str, language, file, kind, limit: int, min_score=None):
        sem = repo["semantic"]
        try:
            index = self._load_index(repo, sem)
        except (vector_index.IndexUnavailable, OSError, ValueError):
            return [], 0
        allowed = self._allowed_ids(repo, sem["generation"], language, file, kind)
        scores, ids = index.search(qvec, max(limit * 3, 30), allowed)
        if len(ids) == 0:
            return [], index.ntotal
        docs = {d["chunk_id"]: d for d in self.db.code_chunks.find(
            {"repo_id": repo["_id"], "generation": sem["generation"], "chunk_id": {"$in": [int(i) for i in ids]}}, {"_id": 0})}
        q_tokens = set(tokens(query))
        threshold = settings.SEARCH_MIN_SCORE if min_score is None else min_score
        out = []
        for score, cid in zip(scores, ids):
            doc = docs.get(int(cid))
            if doc is None:
                continue
            overlap = _keyword_overlap(q_tokens, doc)
            if float(score) < threshold and overlap == 0:
                continue
            out.append({"repo_id": str(repo["_id"]), "repo_name": repo.get("name", ""), "path": doc["path"],
                        "language": doc["language"], "kind": doc["kind"], "name": doc["name"],
                        "qualified_name": doc["qualified_name"], "signature": doc.get("signature", ""),
                        "start_line": doc["start_line"], "end_line": doc["end_line"], "snippet": doc["code"],
                        "truncated": doc.get("truncated", False), "semantic_score": round(float(score), 4),
                        "keyword_overlap": round(overlap, 2), "score": round(float(score) + LEXICAL_WEIGHT * overlap, 4)})
        return out, index.ntotal

    # ================================================================ issue recommendations: "related code in your repositories"
    def related_code(self, user_id: str, queries: Dict[str, str], per_issue: int = 3, min_score: Optional[float] = None) -> Dict[str, list]:
        """For each (key -> issue text) the best matching code in the user's indexed repositories. Metadata only (no code
        is copied into the stored recommendation run). Returns {} when nothing is searchable or the embedder is not semantic."""
        embedder = embeddings.get_embedder()
        if not queries or not embedder.is_semantic:
            return {}
        repos, _ = self._partition(self.usable_repos(user_id), embedder)
        if not repos:
            return {}
        min_score = settings.RELATED_CODE_MIN_SCORE if min_score is None else min_score
        keys = list(queries)
        vectors = embedder.encode([queries[k][:MAX_QUERY_CHARS * 3] for k in keys])
        result = {}
        for key, qvec in zip(keys, vectors):
            hits = []
            for repo in repos:
                found, _ = self._search_repo(repo, qvec, "", None, None, None, per_issue, min_score=min_score)
                hits.extend(found)
            hits = [h for h in hits if h["semantic_score"] >= min_score]
            hits.sort(key=lambda h: -h["score"])
            result[key] = [{k: h[k] for k in ("repo_id", "repo_name", "path", "kind", "qualified_name", "start_line", "end_line")}
                           | {"score": h["semantic_score"]} for h in hits[:per_issue]]
        return {k: v for k, v in result.items() if v}
