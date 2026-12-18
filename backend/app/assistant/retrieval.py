"""What the assistant looks at before it answers: intent, relevant code, and a repository overview.

Everything returned from here is evidence that really exists in the user's stored copy. The answer composer may only
point at these snippets, never at files it has not been shown.
"""
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..config import settings
from ..semantic import embeddings
from ..semantic.service import SemanticError, SemanticService
from ..semantic.text import tokens
from .review import read_text_safely

INTENTS = ("security", "bugs", "improve", "tasks", "files", "architecture", "explain", "locate", "general")

_RULES = [
    ("security", r"\b(vulnerab\w*|security|insecure|exploit\w*|injection|xss|csrf|secrets?\b|hard-?coded)"),
    ("tasks", r"\b(dev(elopment)? tasks?|task list|to-?do list|backlog|tickets?|break (it )?down|work items?|action items?|generate tasks?)"),
    ("bugs", r"\b(bugs?|code smells?|smells?|errors? prone|buggy|defects?|problems? in)"),
    ("files", r"\b(which|what) (files?|modules?|parts?)\b.*\b(modify|change|edit|touch|update)|\bwhere (should|do|would) i (add|change|modify|put|implement)|\bfiles? (should|do|would) i\b"),
    ("improve", r"\b(improv\w*|optimi[sz]\w*|best practices?|refactor\w*|enhanc\w*|clean ?up|make (it|this) better|suggest\w*)"),
    ("architecture", r"\b(architecture|overview|high[- ]level|how is .* (organi[sz]ed|structured)|project structure|structure of|big picture|tech stack)"),
    ("explain", r"\b(explain|what does|what is|how does|walk me through|describe|summari[sz]e|what do(es)? .* do)\b"),
    ("locate", r"\b(where|which file|find|locate|look(s)? for|configured|defined|declared)\b"),
]
_FOLLOW_UP = re.compile(r"\b(it|this|that|these|those|them|there|here|same|above|previous|again|more|also|too|why|how about)\b", re.I)
_EXPAND = {                                         # a few extra words per topic: helps the keyword-style fallback
    "database": "db mongo sql connect connection client collection", "db": "database mongo sql connect connection",
    "auth": "login password token jwt session credential user", "authentication": "login password token jwt session credential user auth",
    "login": "password token session auth credential", "config": "settings environment env configuration",
    "configured": "settings environment env config", "api": "route endpoint router request response",
    "test": "pytest unittest assert", "email": "mail smtp send",
}
_IDENT = re.compile(r"`([A-Za-z_][\w.]{1,80})`|\b([a-z]+(?:_[a-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)\b")
_ENTRY = ("main.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "server.js", "app.js", "index.js", "index.ts", "main.ts", "main.go",
          "main.java", "program.cs", "index.html", "cli.py", "__main__.py")


def classify(message: str) -> str:
    text = (message or "").lower()
    for intent, pattern in _RULES:
        if re.search(pattern, text):
            return intent
    return "general"


def expand_query(message: str) -> str:
    extra = []
    for word in re.findall(r"[a-z]+", message.lower()):
        if word in _EXPAND:
            extra.append(_EXPAND[word])
    return (message + " " + " ".join(extra)).strip()[:600]


def resolve_follow_up(message: str, focus: Optional[dict]) -> str:
    """Short or pronoun-heavy questions inherit the topic of the previous turn, so "and how is it tested?" still searches
    for the right thing."""
    if not focus or not focus.get("last_query"):
        return message
    words = re.findall(r"\w+", message)
    if len(words) <= 5 or (len(words) <= 9 and _FOLLOW_UP.search(message)):
        return f"{focus['last_query']} {message}"[:600]
    return message


def mentioned_symbols(message: str) -> List[str]:
    found = []
    for m in _IDENT.finditer(message):
        name = (m.group(1) or m.group(2) or "").strip(".")
        if name and name not in found:
            found.append(name)
    for m in re.finditer(r"\b(?:function|class|method|def)\s+([A-Za-z_]\w+)", message):
        if m.group(1) not in found:
            found.append(m.group(1))
    return found[:5]


def feature_phrase(message: str) -> str:
    m = re.search(r"\b(?:add|adding|implement|implementing|support|build|create|integrate|enable)\s+(?:an?\s+|the\s+)?(.{3,80}?)(?:[?.!]|$)", message, re.I)
    return (m.group(1).strip() if m else "").strip()


class Retriever:
    def __init__(self, db, storage, semantic: Optional[SemanticService] = None):
        self.db, self.storage = db, storage
        self.semantic = semantic or SemanticService(db, storage)

    # ------------------------------------------------------------ helpers
    def repo_files(self, repo: dict) -> List[dict]:
        return list(self.db.repository_files.find({"repo_id": repo["_id"], "user_id": repo["user_id"]},
                                                  {"_id": 0, "path": 1, "size": 1, "language": 1}).sort("path", 1))

    def _root(self, repo: dict) -> Path:
        return self.storage.current_dir(str(repo["user_id"]), str(repo["_id"]))

    @staticmethod
    def _hit(repo: dict, d: dict, score: float, why: str) -> dict:
        return {"repo_id": str(repo["_id"]), "path": d["path"], "start_line": d.get("start_line", 1), "end_line": d.get("end_line", 1),
                "name": d.get("qualified_name") or d.get("name") or "", "kind": d.get("kind", "snippet"), "language": d.get("language", ""),
                "signature": d.get("signature", ""), "docstring": (d.get("docstring") or "")[:400],
                "code": d.get("code") or d.get("snippet") or "", "score": round(float(score), 4), "why": why}

    # ------------------------------------------------------------ named code
    def named_code(self, repo: dict, symbols: List[str], message: str, files: List[dict]) -> List[dict]:
        """Exact matches first: a function / class the user named, or a file the user mentioned."""
        sem = repo.get("semantic") or {}
        out: List[dict] = []
        if sem.get("status") == "ready" and sem.get("generation") and symbols:
            for sym in symbols:
                tail = sym.split(".")[-1]
                for d in self.db.code_chunks.find({"repo_id": repo["_id"], "generation": sem["generation"],
                                                   "$or": [{"name": tail}, {"qualified_name": sym}]}, {"_id": 0}).limit(3):
                    out.append(self._hit(repo, d, 1.0, f"you asked about `{sym}`"))
        lowered = message.lower()
        for f in files:
            base = f["path"].rsplit("/", 1)[-1].lower()
            if len(base) >= 4 and ("." in base) and (f["path"].lower() in lowered or re.search(r"(?<![\w./-])" + re.escape(base) + r"(?![\w-])", lowered)):
                text = read_text_safely(self._root(repo), f["path"], 60_000)
                if text:
                    lines = text.splitlines()[:80]
                    out.append(self._hit(repo, {"path": f["path"], "start_line": 1, "end_line": len(lines), "kind": "module",
                                                "name": base, "language": f.get("language", ""), "code": "\n".join(lines)}, 0.95,
                                         f"you mentioned {f['path']}"))
                if len(out) >= 6:
                    break
        return out

    # ------------------------------------------------------------ search
    def search(self, repo: dict, query: str, limit: int) -> Tuple[List[dict], str, str]:
        """(hits, mode, note). mode is 'semantic' when the repository's vector index answered, otherwise 'keyword'."""
        uid, rid = str(repo["user_id"]), str(repo["_id"])
        sem = repo.get("semantic") or {}
        note = ""
        if sem.get("status") == "ready":
            try:
                res = self.semantic.search(uid, query, repo_ids=[rid], limit=limit)
                if not res["not_searched"]:
                    hits = [self._hit(repo, {**h, "code": h["snippet"]}, h["score"], "similar in meaning to your question") for h in res["results"]]
                    if hits:
                        return hits, "semantic" if res["backend"]["semantic"] else "keyword-embedding", ""
                    note = "The search index found nothing close to your question; falling back to a keyword scan."
                else:
                    note = "The search index could not be used (" + res["not_searched"][0]["reason"] + "); using a keyword scan."
            except (SemanticError, embeddings.EmbeddingUnavailable) as exc:
                note = f"The search index is unavailable ({getattr(exc, 'message', exc)}); using a keyword scan."
        else:
            note = "This repository has no search index yet, so a keyword scan was used. Build the index on the repository page for better answers."
        return self.keyword_scan(repo, query, limit), "keyword", note

    def keyword_scan(self, repo: dict, query: str, limit: int, window: int = 24) -> List[dict]:
        wanted = set(tokens(query))
        if not wanted:
            return []
        root, scored = self._root(repo), []
        files = [f for f in self.repo_files(repo) if f.get("size", 0) <= 200_000 and f.get("language")][:600]
        for f in files:
            path_hits = len(wanted & set(tokens(f["path"])))
            text = read_text_safely(root, f["path"], 200_000)
            if text is None:
                continue
            lines = text.splitlines()
            best, best_i = 0.0, 0
            line_scores = []
            for i, line in enumerate(lines[:4000]):
                s = len(wanted & set(tokens(line[:300]))) / len(wanted)
                line_scores.append(s)
                if s > best:
                    best, best_i = s, i
            if best == 0 and path_hits == 0:
                continue
            start = max(0, best_i - 3)
            end = min(len(lines), start + window)
            scored.append((best + 0.3 * path_hits / len(wanted), f, start, end, lines))
        scored.sort(key=lambda t: -t[0])
        return [self._hit(repo, {"path": f["path"], "start_line": s + 1, "end_line": e, "kind": "snippet", "name": "",
                                 "language": f.get("language", ""), "code": "\n".join(lines[s:e])}, min(score, 1.0), "contains words from your question")
                for score, f, s, e, lines in scored[:limit]]

    def gather(self, repo: dict, message: str, search_text: str, limit: int, files: List[dict]) -> Dict:
        named = self.named_code(repo, mentioned_symbols(message), message, files)
        hits, mode, note = self.search(repo, expand_query(search_text), limit)
        merged, seen = [], set()
        for h in named + hits:
            key = (h["path"], h["start_line"])
            if key in seen or any(h["path"] == m["path"] and h["start_line"] <= m["end_line"] and m["start_line"] <= h["end_line"] for m in merged):
                continue
            seen.add(key)
            merged.append(h)
        return {"hits": merged[:limit], "mode": mode, "note": note, "named": len(named)}


# ---------------------------------------------------------------- architecture overview
def overview(repo: dict, files: List[dict]) -> dict:
    """Facts only: languages, frameworks, folders, entry points - all read from what RepoLens stored at import time."""
    folders = Counter()
    for f in files:
        parts = f["path"].split("/")
        folders[parts[0] if len(parts) > 1 else "(root)"] += 1
    langs_by_folder: Dict[str, Counter] = {}
    for f in files:
        parts = f["path"].split("/")
        top = parts[0] if len(parts) > 1 else "(root)"
        if f.get("language"):
            langs_by_folder.setdefault(top, Counter())[f["language"]] += 1
    entries = [f["path"] for f in files if f["path"].rsplit("/", 1)[-1].lower() in _ENTRY and f["path"].count("/") <= 2][:8]
    return {
        "name": repo.get("name", ""), "primary_language": repo.get("primary_language"),
        "languages": [{"name": l["name"], "files": l["files"], "percent": l["percent"]} for l in (repo.get("languages") or [])[:6]],
        "frameworks": [{"name": f["name"], "kind": f.get("kind", ""), "evidence": (f.get("evidence") or [])[:2]} for f in (repo.get("frameworks") or [])[:12]],
        "folders": [{"name": n, "files": c, "languages": [l for l, _ in langs_by_folder.get(n, Counter()).most_common(2)]} for n, c in folders.most_common(10)],
        "entry_points": entries, "manifests": (repo.get("manifests") or [])[:8], "file_count": len(files),
    }
