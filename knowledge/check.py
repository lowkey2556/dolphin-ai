"""Confirm the FAISS index and the chunks table agree: same count, same ids,
and the index was built with the embedding model now configured.

Run:  python -m knowledge.check   (exit code 1 on mismatch)
"""

import sys
from pathlib import Path

from knowledge import index as faiss_index
from knowledge.models import EMBED_MODEL
from records.db import connect


def check_index(index_path: Path = faiss_index.INDEX_PATH, model: str = EMBED_MODEL) -> list[str]:
    problems: list[str] = []
    if not index_path.exists():
        return [f"no index at {index_path}"]
    idx, meta = faiss_index.load(index_path)
    with connect() as conn:
        db_ids = {r["id"] for r in conn.execute("SELECT id FROM chunks").fetchall()}
    ix_ids = faiss_index.ids_in(idx)
    if len(ix_ids) != len(set(ix_ids)):
        problems.append("index has duplicate ids")
    if idx.ntotal != len(db_ids):
        problems.append(f"count differs: index {idx.ntotal}, chunks table {len(db_ids)}")
    missing = db_ids - set(ix_ids)
    extra = set(ix_ids) - db_ids
    if missing:
        problems.append(f"{len(missing)} chunk ids not in index, e.g. {sorted(missing)[:5]}")
    if extra:
        problems.append(f"{len(extra)} index ids not in chunks table, e.g. {sorted(extra)[:5]}")
    if meta.get("model") != model:
        problems.append(f"index built with '{meta.get('model')}', configured model is '{model}'")
    if meta.get("count") != idx.ntotal:
        problems.append("meta count does not match index")
    return problems


if __name__ == "__main__":
    found = check_index()
    for p in found:
        print("MISMATCH:", p)
    print("OK: index and chunks table match" if not found else f"{len(found)} problem(s)")
    sys.exit(1 if found else 0)
