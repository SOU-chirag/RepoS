"""Text -> vector. Two interchangeable embedders behind one tiny interface.

* SentenceTransformerEmbedder - the real thing (default model all-MiniLM-L6-v2, 384 dimensions). It understands
  meaning, so "where is authentication handled?" lands on `verify_password` or `get_current_user` although neither
  name contains the query words. Needs `pip install sentence-transformers` (PyTorch) and downloads the model once.
* HashingEmbedder - an offline fallback with no dependencies besides numpy. It matches on shared word pieces only
  (identifiers are split: `getCurrentUser` -> get, current, user), so it behaves like fuzzy keyword search. It keeps the
  application and the test-suite running on machines without PyTorch; `is_semantic` is False so the recommender
  never mixes its scores into the issue ranking.

Every embedder returns float32 vectors of unit length, so an inner product IS the cosine similarity.
"""
import hashlib
import importlib.util
import logging
import threading
import zlib
from typing import List, Optional

import numpy as np

from ..config import settings
from .text import tokens

log = logging.getLogger("repolens.semantic")


class EmbeddingUnavailable(RuntimeError):
    """The configured embedding backend cannot be used (package missing, model could not be loaded ...)."""


class Embedder:
    name = "base"
    model = ""
    is_semantic = False

    def encode(self, texts: List[str]) -> np.ndarray:                      # pragma: no cover - interface
        raise NotImplementedError

    def identity(self) -> dict:
        """What an index must have been built with to be searchable by this embedder."""
        return {"backend": self.name, "model": self.model}


def _unit(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (matrix / norms).astype(np.float32)


class HashingEmbedder(Embedder):
    """Signed feature hashing of word stems + character trigrams (deterministic, no training, no download)."""
    name = "hashing"
    is_semantic = False

    def __init__(self, dim: int = 512):
        self.dim = dim
        self.model = f"hashing-{dim}"

    @staticmethod
    def _hash(token: str) -> int:
        return zlib.crc32(token.encode("utf-8"))

    def _features(self, text: str):
        for word in tokens(text):
            yield word, 1.0
            if len(word) >= 5:                                   # trigrams make 'authent' ~ 'authenticat'
                for i in range(len(word) - 2):
                    yield "#" + word[i:i + 3], 0.25

    def encode(self, texts: List[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            counts = {}
            for feature, weight in self._features(text):
                counts[feature] = counts.get(feature, 0.0) + weight
            for feature, value in counts.items():
                h = self._hash(feature)
                out[row, h % self.dim] += (1.0 if (h >> 16) & 1 else -1.0) * (1.0 + np.log(value) if value >= 1 else value)
        return _unit(out)


class SentenceTransformerEmbedder(Embedder):
    name = "sentence-transformers"
    is_semantic = True

    def __init__(self, model_name: str, batch_size: int = 32):
        self.model = model_name
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer        # imported late: it pulls in PyTorch
                log.info("Loading embedding model %s (the first run downloads it)", self.model)
                self._model = SentenceTransformer(self.model)
            except Exception as exc:
                raise EmbeddingUnavailable(
                    f"The embedding model '{self.model}' could not be loaded ({exc.__class__.__name__}: {exc}). "
                    "Check the internet connection for the first download, or set EMBEDDING_BACKEND=hashing "
                    "to run without it.") from exc
        return self._model

    def encode(self, texts: List[str]) -> np.ndarray:
        with self._lock:                                         # one thread at a time inside the model
            model = self._load()
            vectors = model.encode(list(texts), batch_size=self.batch_size, convert_to_numpy=True,
                                   normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32).reshape(len(texts), -1)


# ---------------------------------------------------------------- factory
_cache: dict = {}
_cache_lock = threading.Lock()


def sentence_transformers_installed() -> bool:
    return importlib.util.find_spec("sentence_transformers") is not None


def get_embedder() -> Embedder:
    """The embedder selected by EMBEDDING_BACKEND (one shared instance, so the model is loaded only once)."""
    backend = settings.EMBEDDING_BACKEND
    if backend not in ("auto", "sentence-transformers", "hashing"):
        raise EmbeddingUnavailable(f"Unknown EMBEDDING_BACKEND '{backend}' (use auto, sentence-transformers or hashing).")
    if backend == "auto":
        backend = "sentence-transformers" if sentence_transformers_installed() else "hashing"
        if backend == "hashing":
            log.warning("sentence-transformers is not installed: using the offline keyword-style embedder. "
                        "Run 'pip install sentence-transformers' for real semantic search.")
    elif backend == "sentence-transformers" and not sentence_transformers_installed():
        raise EmbeddingUnavailable("EMBEDDING_BACKEND=sentence-transformers but the package is not installed "
                                   "(pip install sentence-transformers).")
    key = (backend, settings.EMBEDDING_MODEL if backend == "sentence-transformers" else "")
    with _cache_lock:
        if key not in _cache:
            _cache[key] = (SentenceTransformerEmbedder(settings.EMBEDDING_MODEL, settings.EMBEDDING_BATCH_SIZE)
                           if backend == "sentence-transformers" else HashingEmbedder())
        return _cache[key]


def text_digest(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8"), digest_size=12).hexdigest()
