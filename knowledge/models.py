"""Embedding and reranking models, CPU only. Loaded lazily and cached.

Defaults: intfloat/multilingual-e5-base (768-d) and BAAI/bge-reranker-base.
Override with EMBED_MODEL / RERANK_MODEL. Models download once into the
Hugging Face cache (HF_HOME); after that everything runs offline.

HashEmbedder and IdentityReranker are tiny stand-ins for unit tests.
"""

import hashlib
import os
import re
from functools import lru_cache
from typing import Protocol

import numpy as np

EMBED_MODEL = os.environ.get("EMBED_MODEL", "intfloat/multilingual-e5-base")
RERANK_MODEL = os.environ.get("RERANK_MODEL", "BAAI/bge-reranker-base")
# Passages are scored shortest first in small batches, so short ones are not
# padded to the longest. Same scores; on the 30 eval questions in Docker
# (2026-12-17) rerank time fell from 4.9 s to 2.9 s per search (batch 1: 3.7 s,
# 2: 2.9 s, 8: 3.4 s, 32 = the old single batch: 4.9 s).
RERANK_BATCH = 4


class Embedder(Protocol):
    name: str
    dim: int

    def embed_passages(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> list[float]: ...


def load_local_first(cls, name: str, **kwargs):
    """Load a model from the local cache without touching the network.

    Only a model that isn't cached yet (a fresh install) is downloaded. Without
    this, every load first asks huggingface.co for updates, and with no network
    each of those requests retries for about a minute before using the cache.
    """
    try:
        return cls(name, local_files_only=True, **kwargs)
    except Exception:    # not in the cache yet: download it once
        return cls(name, **kwargs)


class E5Embedder:
    """e5 models expect 'query: ' / 'passage: ' prefixes."""

    def __init__(self, name: str = EMBED_MODEL):
        from sentence_transformers import SentenceTransformer
        self.name = name
        self.model = load_local_first(SentenceTransformer, name, device="cpu")
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return self.model.encode([f"passage: {t}" for t in texts], batch_size=16,
                                 normalize_embeddings=True, convert_to_numpy=True).astype("float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self.model.encode([f"query: {text}"], normalize_embeddings=True,
                                 convert_to_numpy=True).astype("float32")


class CrossEncoderReranker:
    def __init__(self, name: str = RERANK_MODEL):
        from sentence_transformers import CrossEncoder
        self.model = load_local_first(CrossEncoder, name, device="cpu", max_length=512)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        order = sorted(range(len(passages)), key=lambda i: len(passages[i]))
        raw = self.model.predict([(query, passages[i]) for i in order], batch_size=RERANK_BATCH)
        scores = [0.0] * len(passages)
        for pos, i in enumerate(order):
            scores[i] = float(raw[pos])
        return scores


class HashEmbedder:
    """Deterministic bag-of-words hashing. For tests only."""

    name = "test-hash-256"
    dim = 256

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), "float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)[None, :]


class IdentityReranker:
    """Keeps the incoming order. For tests and when no reranker is available."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        return [float(len(passages) - i) for i in range(len(passages))]


@lru_cache
def default_embedder() -> Embedder:
    return E5Embedder()


@lru_cache
def default_reranker() -> Reranker:
    try:
        return CrossEncoderReranker()
    except Exception:   # model missing offline: fall back to fused order
        return IdentityReranker()
