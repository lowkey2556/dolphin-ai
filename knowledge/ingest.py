"""Ingest PDFs into PostgreSQL (text, tags, citations) and FAISS (vectors).

Full rebuild each run: documents and chunks are replaced in one transaction,
every chunk is embedded, and the index is written before the transaction
commits. If embedding or writing fails, the database is rolled back, so the
index and the chunk table can't drift apart. scripts/check_index.py confirms.

Run:  python -m knowledge.ingest docs/samples/*.pdf
"""

import hashlib
import sys
from pathlib import Path

from knowledge import index as faiss_index
from knowledge.models import Embedder, default_embedder
from knowledge.parse import parse_pdf
from records.db import connect, init_db


def passage_text(title: str, heading: str, section: str, text: str) -> str:
    return f"{title}. {heading}. {section} {text}"


def ingest(pdfs: list[Path], embedder: Embedder | None = None,
           index_path: Path = faiss_index.INDEX_PATH) -> dict:
    embedder = embedder or default_embedder()
    docs = [parse_pdf(Path(p)) for p in pdfs]
    seen = [d.doc_id for d in docs]
    if len(set(seen)) != len(seen):
        raise ValueError(f"duplicate doc ids: {seen}")

    with connect() as conn, conn.transaction():
        conn.execute("DELETE FROM documents")          # cascades to chunks
        for path, d in zip(pdfs, docs):
            conn.execute(
                "INSERT INTO documents (doc_id, title, tags, revision, source_path, sha256)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (d.doc_id, d.title, d.tags, d.revision, Path(path).name,
                 hashlib.sha256(Path(path).read_bytes()).hexdigest()))
            for c in d.chunks:
                conn.execute(
                    "INSERT INTO chunks (doc_id, section, heading, page, text, tags)"
                    " VALUES (%s, %s, %s, %s, %s, %s)",
                    (d.doc_id, c.section, c.heading, c.page, c.text, d.tags))
        rows = conn.execute(
            "SELECT c.id, c.section, c.heading, c.text, d.title FROM chunks c"
            " JOIN documents d USING (doc_id) ORDER BY c.id").fetchall()
        vectors = embedder.embed_passages(
            [passage_text(r["title"], r["heading"], r["section"], r["text"]) for r in rows])
        idx = faiss_index.build([r["id"] for r in rows], vectors)
        faiss_index.save(idx, embedder.name, index_path)
    return {"documents": len(docs), "chunks": len(rows), "model": embedder.name}


if __name__ == "__main__":
    init_db()
    print(ingest([Path(p) for p in sys.argv[1:]]))
