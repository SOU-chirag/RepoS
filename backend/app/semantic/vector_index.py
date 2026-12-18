"""Vector index of ONE repository: inner-product search over unit vectors (= cosine similarity).

FaissFlatIndex uses FAISS (exact search - for the few thousand chunks of a repository this is milliseconds and needs
no tuning). NumpyFlatIndex does the same with plain numpy, so search still works where FAISS cannot be installed.
Both can restrict a search to a set of allowed chunk ids (that is how the language / file / kind filters work: the
database picks the matching chunk ids, the index only ranks those).

On disk:  <dir>/index.faiss (or vectors.npy)  +  <dir>/meta.json  (written by service.py)
Vector number i belongs to the chunk whose `chunk_id` is i.
"""
import importlib.util
import json
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from ..config import settings


class IndexUnavailable(RuntimeError):
    pass


def faiss_installed() -> bool:
    return importlib.util.find_spec("faiss") is not None


class FaissFlatIndex:
    format = "faiss"
    FILE = "index.faiss"

    def __init__(self, dim: int, index=None):
        import faiss
        self._faiss = faiss
        self.dim = dim
        self.index = index if index is not None else faiss.IndexFlatIP(dim)

    @property
    def ntotal(self) -> int:
        return int(self.index.ntotal)

    def add(self, vectors: np.ndarray) -> None:
        self.index.add(np.ascontiguousarray(vectors, dtype=np.float32))

    def search(self, query: np.ndarray, k: int, allowed: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
        k = min(k, self.ntotal)
        if k <= 0 or (allowed is not None and len(allowed) == 0):
            return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int64)
        params = None
        if allowed is not None:
            params = self._faiss.SearchParameters()
            params.sel = self._faiss.IDSelectorBatch(np.ascontiguousarray(allowed, dtype=np.int64))
        scores, ids = self.index.search(np.ascontiguousarray(query.reshape(1, -1), dtype=np.float32), k, params=params)
        keep = ids[0] >= 0
        return scores[0][keep], ids[0][keep].astype(np.int64)

    def save(self, directory: Path) -> None:
        self._faiss.write_index(self.index, str(Path(directory) / self.FILE))

    @classmethod
    def load(cls, directory: Path, dim: int) -> "FaissFlatIndex":
        if not faiss_installed():
            raise IndexUnavailable("This index was built with FAISS, which is not installed. Re-index the repository.")
        import faiss
        return cls(dim, faiss.read_index(str(Path(directory) / cls.FILE)))


class NumpyFlatIndex:
    format = "numpy"
    FILE = "vectors.npy"

    def __init__(self, dim: int, vectors: Optional[np.ndarray] = None):
        self.dim = dim
        self.vectors = vectors if vectors is not None else np.zeros((0, dim), dtype=np.float32)

    @property
    def ntotal(self) -> int:
        return int(self.vectors.shape[0])

    def add(self, vectors: np.ndarray) -> None:
        self.vectors = np.vstack([self.vectors, np.asarray(vectors, dtype=np.float32)])

    def search(self, query: np.ndarray, k: int, allowed: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
        ids = np.arange(self.ntotal, dtype=np.int64) if allowed is None else np.asarray(allowed, dtype=np.int64)
        ids = ids[(ids >= 0) & (ids < self.ntotal)]
        if len(ids) == 0 or k <= 0:
            return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int64)
        scores = self.vectors[ids] @ np.asarray(query, dtype=np.float32).reshape(-1)
        order = np.argsort(-scores, kind="stable")[:k]
        return scores[order].astype(np.float32), ids[order]

    def save(self, directory: Path) -> None:
        np.save(Path(directory) / self.FILE, self.vectors, allow_pickle=False)

    @classmethod
    def load(cls, directory: Path, dim: int) -> "NumpyFlatIndex":
        return cls(dim, np.load(Path(directory) / cls.FILE, allow_pickle=False))


def new_index(dim: int):
    """FAISS when available (VECTOR_BACKEND auto/faiss), otherwise numpy."""
    choice = settings.VECTOR_BACKEND
    if choice == "numpy" or (choice == "auto" and not faiss_installed()):
        return NumpyFlatIndex(dim)
    if not faiss_installed():
        raise IndexUnavailable("VECTOR_BACKEND=faiss but faiss-cpu is not installed (pip install faiss-cpu).")
    return FaissFlatIndex(dim)


def load_index(directory: Path, fmt: str, dim: int):
    cls = {"faiss": FaissFlatIndex, "numpy": NumpyFlatIndex}.get(fmt)
    if cls is None:
        raise IndexUnavailable("Unknown index format. Re-index the repository.")
    return cls.load(directory, dim)


def write_meta(directory: Path, meta: dict) -> None:
    (Path(directory) / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def read_meta(directory: Path) -> Optional[dict]:
    try:
        return json.loads((Path(directory) / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
