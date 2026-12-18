"""Retrieval tools over the USER'S OWN stored repositories (Sprint 2): which ones exist, whether a GitHub repository is
already imported, and safe read access to its files. Always scoped to the owning user; files are read as text only."""
from typing import List, Optional

from ...config import settings
from ...repositories.storage import RepoStorage
from ...store import to_oid


class RepositoryTools:
    def __init__(self, db, storage: RepoStorage, user_id: str):
        self.db, self.storage, self.user_id = db, storage, user_id

    def _own(self, extra: Optional[dict] = None) -> dict:
        return {"user_id": to_oid(self.user_id), **(extra or {})}

    @staticmethod
    def _brief(doc: dict) -> dict:
        sem = doc.get("semantic") or {}
        gh = doc.get("github") or {}
        return {"id": str(doc["_id"]), "name": doc.get("name", ""), "github": gh.get("full_name"),
                "primary_language": doc.get("primary_language"), "languages": [l["name"] for l in doc.get("languages", [])][:6],
                "frameworks": [f["name"] for f in doc.get("frameworks", [])][:12], "file_count": (doc.get("stats") or {}).get("file_count", 0),
                "indexed": sem.get("status") == "ready"}

    def list_ready(self) -> List[dict]:
        return [self._brief(d) for d in self.db.repositories.find(self._own({"status": "ready"})).sort("updated_at", -1)]

    def find_by_github(self, full_name: str) -> Optional[dict]:
        """The user's imported copy of this GitHub repository, if any."""
        doc = self.db.repositories.find_one(self._own({"status": "ready", "github.full_name_lower": full_name.lower()}))
        return self._brief(doc) if doc else None

    def skill_evidence(self) -> dict:
        """Languages and frameworks that appear in the user's own repositories (evidence beyond the skills they typed)."""
        languages, frameworks = {}, {}
        for repo in self.list_ready():
            for lang in repo["languages"]:
                languages.setdefault(lang.lower(), repo["name"])
            for fw in repo["frameworks"]:
                frameworks.setdefault(fw.lower(), repo["name"])
        return {"languages": languages, "frameworks": frameworks}

    def read_file(self, repo_id: str, path: str, max_bytes: Optional[int] = None) -> Optional[str]:
        """Text of one file of one of the user's repositories; refuses links and anything outside the stored copy."""
        max_bytes = settings.AGENT_MAX_FILE_BYTES if max_bytes is None else max_bytes
        doc = self.db.repositories.find_one(self._own({"_id": to_oid(repo_id), "status": "ready"}))
        if doc is None:
            return None
        root = self.storage.current_dir(self.user_id, repo_id).resolve()
        target = root / path
        try:
            resolved = target.resolve()
            if root not in resolved.parents or target.is_symlink() or not resolved.is_file():
                return None
            return resolved.read_bytes()[:max_bytes].decode("utf-8", "replace")
        except OSError:
            return None
