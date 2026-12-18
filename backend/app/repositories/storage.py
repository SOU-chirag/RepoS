"""Disk storage for the extracted repository copies.

Layout:   <REPO_STORAGE_DIR>/<user_id>/<repo_id>/current/...   (the live copy)
                                                  /.staging-xxxx/  (being built; swapped in when it is complete)
          <REPO_STORAGE_DIR>/.incoming/             (uploaded ZIPs waiting to be processed)

SAFETY RULES
* Every path is built from two MongoDB ObjectId strings (24 hex characters, validated here) - never from anything a
  user typed, so a user cannot steer us to another folder.
* Before anything is deleted the resolved path is checked to be inside the storage root.
* Files are only ever written, read as data and deleted. Nothing here (or anywhere in the package) runs them.
"""
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path

_OID = re.compile(r"^[0-9a-f]{24}$")


class StorageError(Exception):
    pass


def _oid(value) -> str:
    value = str(value)
    if not _OID.match(value):
        raise StorageError("Invalid identifier")
    return value


class RepoStorage:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------- paths ----------
    def repo_dir(self, user_id, repo_id) -> Path:
        path = (self.root / _oid(user_id) / _oid(repo_id)).resolve()
        if self.root not in path.parents:
            raise StorageError("Path escapes the storage root")
        return path

    def current_dir(self, user_id, repo_id) -> Path:
        return self.repo_dir(user_id, repo_id) / "current"

    def has_copy(self, user_id, repo_id) -> bool:
        return self.current_dir(user_id, repo_id).is_dir()

    # ---------- incoming uploads ----------
    def new_incoming_file(self, suffix: str = ".zip") -> Path:
        folder = self.root / ".incoming"
        folder.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="up-", suffix=suffix, dir=folder)
        os.close(fd)
        os.chmod(name, 0o600)
        return Path(name)

    @staticmethod
    def discard_file(path) -> None:
        try:
            Path(path).unlink()
        except (FileNotFoundError, OSError):
            pass

    def purge_stale_incoming(self, max_age_seconds: int = 3600) -> int:
        """Remove leftovers of uploads that were interrupted (called at start-up)."""
        folder, removed = self.root / ".incoming", 0
        if not folder.is_dir():
            return 0
        for item in folder.iterdir():
            try:
                if item.is_file() and time.time() - item.stat().st_mtime > max_age_seconds:
                    item.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    # ---------- staging and swap ----------
    def new_staging(self, user_id, repo_id) -> Path:
        base = self.repo_dir(user_id, repo_id)
        base.mkdir(parents=True, exist_ok=True)
        os.chmod(base.parent, 0o700)
        staging = base / f".staging-{uuid.uuid4().hex[:12]}"
        staging.mkdir(mode=0o700)
        return staging

    def discard_staging(self, staging) -> None:
        self._rmtree_inside_root(Path(staging))

    def promote(self, staging, user_id, repo_id) -> None:
        """Make `staging` the live copy. The old copy is only deleted after the new one is in place, so a failure
        in the middle never leaves the repository without files."""
        staging = Path(staging)
        current = self.current_dir(user_id, repo_id)
        old = None
        if current.exists():
            old = current.with_name(f".old-{uuid.uuid4().hex[:12]}")
            current.rename(old)
        try:
            staging.rename(current)
        except OSError:
            if old is not None:                                  # put the previous version back
                old.rename(current)
            raise
        if old is not None:
            self._rmtree_inside_root(old)

    # ---------- semantic index (Sprint 3) ----------
    # <repo_dir>/semantic/ lives NEXT TO current/, so it is never pushed to GitHub and is removed together with the repository.
    def semantic_dir(self, user_id, repo_id) -> Path:
        return self.repo_dir(user_id, repo_id) / "semantic"

    def new_semantic_staging(self, user_id, repo_id) -> Path:
        base = self.repo_dir(user_id, repo_id)
        base.mkdir(parents=True, exist_ok=True)
        staging = base / f".semantic-staging-{uuid.uuid4().hex[:12]}"
        staging.mkdir(mode=0o700)
        return staging

    def promote_semantic(self, staging, user_id, repo_id) -> None:
        """Swap a finished index in; the previous one is only removed after the new one is in place."""
        staging, live = Path(staging), self.semantic_dir(user_id, repo_id)
        old = None
        if live.exists():
            old = live.with_name(f".semantic-old-{uuid.uuid4().hex[:12]}")
            live.rename(old)
        try:
            staging.rename(live)
        except OSError:
            if old is not None:
                old.rename(live)
            raise
        if old is not None:
            self._rmtree_inside_root(old)

    # ---------- deletion ----------
    def delete_repo(self, user_id, repo_id) -> bool:
        """Remove the whole folder of one repository. Raises if something could not be deleted."""
        path = self.repo_dir(user_id, repo_id)
        if not path.exists():
            return False
        shutil.rmtree(path)                                      # not ignore_errors: the caller must know it failed
        user_folder = path.parent
        try:
            user_folder.rmdir()                                  # only succeeds when empty
        except OSError:
            pass
        return True

    def _rmtree_inside_root(self, path: Path) -> None:
        resolved = path.resolve()
        if self.root not in resolved.parents:
            raise StorageError("Refusing to delete outside the storage root")
        shutil.rmtree(resolved, ignore_errors=True)
