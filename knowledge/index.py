"""FAISS IndexIDMap over inner product (vectors are L2-normalised, so this is
cosine similarity). Vector ids are chunks.id in PostgreSQL.

A small JSON file next to the index records the embedding model and count,
so a query never runs against an index built with a different model.
"""

import json
import os
from pathlib import Path

import faiss
import numpy as np

INDEX_PATH = Path(os.environ.get("INDEX_PATH", "data/index/chunks.faiss"))


def build(ids: list[int], vectors: np.ndarray) -> faiss.IndexIDMap:
    if len(ids) != len(vectors):
        raise ValueError("ids and vectors differ in length")
    index = faiss.IndexIDMap(faiss.IndexFlatIP(vectors.shape[1]))
    if len(ids):
        index.add_with_ids(np.ascontiguousarray(vectors, dtype="float32"), np.asarray(ids, dtype="int64"))
    return index


def save(index: faiss.IndexIDMap, model: str, path: Path = INDEX_PATH) -> None:
    """Write to temp files, then rename, so a reader never sees half an index."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    faiss.write_index(index, str(tmp))
    meta_tmp = path.with_suffix(".meta.tmp")
    meta_tmp.write_text(json.dumps({"model": model, "dim": index.d, "count": index.ntotal}))
    os.replace(tmp, path)
    os.replace(meta_tmp, path.with_suffix(".meta.json"))


def load(path: Path = INDEX_PATH) -> tuple[faiss.IndexIDMap, dict]:
    index = faiss.read_index(str(path))
    meta = json.loads(path.with_suffix(".meta.json").read_text())
    return index, meta


def ids_in(index: faiss.IndexIDMap) -> list[int]:
    return [int(i) for i in faiss.vector_to_array(index.id_map)]
