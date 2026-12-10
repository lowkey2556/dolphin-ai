"""search(): Person A's implementation of the contract. Hybrid search.

1. FAISS: top candidates by cosine similarity, then kept only if the chunk
   has one of the requested tags (tags match ANY; no tags = all documents).
2. PostgreSQL full-text: OR of the query's words, ranked by ts_rank_cd.
3. Merge both lists with reciprocal rank fusion.
4. Rerank the merged top candidates with bge-reranker (CPU).
If the embedding model or index is unavailable, it runs keyword-only, so
search keeps working offline with no models.
"""

from pathlib import Path

from contracts.models import Citation, SearchResult
from knowledge import index as faiss_index
from knowledge.ingest import passage_text
from knowledge.models import Embedder, Reranker, default_embedder, default_reranker
from records.db import connect

RRF_K = 60
CANDIDATES = 50
RERANK_TOP = 20
QUOTE_CHARS = 300


class Searcher:
    def __init__(self, embedder: Embedder | None = None, reranker: Reranker | None = None,
                 index_path: Path = faiss_index.INDEX_PATH):
        self._embedder, self._reranker, self.index_path = embedder, reranker, index_path
        self._index = None
        self.mode = "unloaded"

    def _vector_ids(self, query: str) -> list[int]:
        try:
            embedder = self._embedder or default_embedder()
            if self._index is None:
                self._index, meta = faiss_index.load(self.index_path)
                if meta.get("model") != embedder.name:
                    raise RuntimeError(f"index built with {meta.get('model')}, not {embedder.name}")
        except Exception:
            self.mode = "keyword_only"
            return []
        self.mode = "hybrid"
        n = min(CANDIDATES, self._index.ntotal)
        if n == 0:
            return []
        _, ids = self._index.search(embedder.embed_query(query), n)
        return [int(i) for i in ids[0] if i != -1]

    def search(self, query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
        if not query.strip():
            return []
        vec_ids = self._vector_ids(query)
        tag_filter = "AND tags && %(tags)s" if tags else ""
        with connect() as conn:
            kw = conn.execute(
                "SELECT id FROM chunks, "
                "  CAST(replace(CAST(plainto_tsquery('english', %(q)s) AS text), '&', '|') AS tsquery) AS q "
                f"WHERE tsv @@ q {tag_filter} "
                "ORDER BY ts_rank_cd(tsv, q) DESC, id LIMIT %(n)s",
                {"q": query, "tags": tags, "n": CANDIDATES}).fetchall() \
                if query.strip() else []
            kw_ids = [r["id"] for r in kw]
            rows = {r["id"]: r for r in conn.execute(
                "SELECT c.id, c.doc_id, c.section, c.heading, c.page, c.text, c.tags, d.title "
                "FROM chunks c JOIN documents d USING (doc_id) "
                "WHERE c.id = ANY(%(ids)s) " + ("AND c.tags && %(tags)s" if tags else ""),
                {"ids": list(set(vec_ids) | set(kw_ids)), "tags": tags}).fetchall()}

        vec_ids = [i for i in vec_ids if i in rows]          # tag filter for vectors
        fused: dict[int, float] = {}
        for ranked in (vec_ids, kw_ids):
            for rank, cid in enumerate(ranked):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
        candidates = sorted(fused, key=lambda c: (-fused[c], c))[:RERANK_TOP]
        if not candidates:
            return []

        reranker = self._reranker or default_reranker()
        passages = [passage_text(rows[c]["title"], rows[c]["heading"], rows[c]["section"], rows[c]["text"])
                    for c in candidates]
        scores = reranker.score(query, passages)
        order = sorted(range(len(candidates)), key=lambda i: -scores[i])[:k]
        results = []
        for i in order:
            r = rows[candidates[i]]
            quote = r["text"] if len(r["text"]) <= QUOTE_CHARS else r["text"][:QUOTE_CHARS].rsplit(" ", 1)[0] + " ..."
            results.append(SearchResult(
                text=f"{r['heading']}: {r['section']} {r['text']}",
                score=float(scores[i]),
                citation=Citation(doc_id=r["doc_id"], section=r["section"], page=r["page"], quote=quote)))
        return results


_default: Searcher | None = None


def search(query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
    global _default
    if _default is None:
        _default = Searcher()
    return _default.search(query, tags, k)
