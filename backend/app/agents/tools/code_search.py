"""Code search tools.

* search_my_code  - the Sprint 3 semantic search over the user's OWN indexed repositories.
* rank_remote_files - chunks files that were fetched from a public GitHub repository and ranks the chunks against a
  question (an issue) with the same embedder. Nothing is stored; the vectors live only for this call.
"""
from typing import List

import numpy as np

from ...config import settings
from ...semantic import embeddings
from ...semantic.chunker import chunk_source, looks_binary, looks_generated
from ...semantic.service import SemanticService
from ...repositories.analyzer import detect_language, indexable_languages


class CodeSearchTool:
    def __init__(self, db, storage, user_id: str):
        self.db, self.storage, self.user_id = db, storage, user_id

    def search_my_code(self, query: str, repo_ids: List[str], limit: int = 5) -> List[dict]:
        """Best matching code of the given repositories of this user ([] if they are not indexed or search fails)."""
        if not repo_ids:
            return []
        try:
            res = SemanticService(self.db, self.storage).search(self.user_id, query[:300], repo_ids=repo_ids, limit=limit)
        except Exception:
            return []
        return [{"path": h["path"], "kind": h["kind"], "name": h["qualified_name"], "start_line": h["start_line"],
                 "end_line": h["end_line"], "score": h["score"], "snippet": "\n".join(h["snippet"].splitlines()[:25])}
                for h in res["results"]]

    def rank_remote_files(self, query: str, files: List[dict], identifiers=(), limit: int = 5) -> List[dict]:
        """files: [{path, content}]. Returns the best chunks: [{path, kind, name, start_line, end_line, score, snippet}]."""
        chunks = []
        wanted = indexable_languages()
        for f in files:
            language, _ = detect_language(f["path"])
            if language not in wanted or looks_generated(f["content"], f["path"]) or looks_binary(f["content"][:4096].encode("utf-8", "ignore")):
                continue
            chunks.extend(chunk_source(f["path"], language, f["content"], settings.CHUNK_MAX_LINES))
        if not chunks:
            return []
        embedder = embeddings.get_embedder()
        vectors = embedder.encode([query[:900]] + [c.text for c in chunks])
        sims = vectors[1:] @ vectors[0]
        ids = [i.lower() for i in identifiers if i]
        ranked = []
        for chunk, sim in zip(chunks, sims):
            boost = 0.15 if ids and any(i in chunk.code.lower() for i in ids) else 0.0     # named in the issue -> likely relevant
            ranked.append((float(sim) + boost, chunk))
        ranked.sort(key=lambda x: -x[0])
        out = []
        top = ranked[0][0]
        for score, c in ranked[: limit * 3]:
            if score <= 0.02 or score < 0.35 * top:          # drop weak matches: relative, so it works for any embedder
                continue
            out.append({"path": c.path, "kind": c.kind, "name": c.qualified_name, "start_line": c.start_line, "end_line": c.end_line,
                        "score": round(score, 3), "snippet": "\n".join(c.code.splitlines()[:25])})
            if len(out) >= limit:
                break
        return out
