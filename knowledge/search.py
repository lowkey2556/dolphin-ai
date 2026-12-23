"""search(): Person A's implementation of the contract. Hybrid search.

1. FAISS: top candidates by cosine similarity, then kept only if the chunk
   has one of the requested tags (tags match ANY; no tags = all documents).
2. PostgreSQL full-text: OR of the query's words, ranked by ts_rank_cd.
3. Merge both lists with reciprocal rank fusion (RRF).
4. Rerank the merged top candidates with bge-reranker (CPU) and blend its
   score 50/50 with the RRF rank (both min-max normalised).
If the embedding model or index is unavailable, it runs keyword-only, so
search keeps working offline with no models.
"""

from dataclasses import dataclass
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
CONTEXT_CHARS = 1200


@dataclass(frozen=True)
class SearchConfig:
    # Chosen on the 20-question dev set (knowledge/tune.py, 2026-12-10):
    # weight 0.5 scored 19/20 vs 15/20 for reranker-only; section context
    # scored at most 17/20 and is off. Test set (eval_set.yaml): 9/10.
    rerank_weight: float = 0.5          # 1.0 = reranker only; 0.0 = RRF order only
    section_context: bool = False       # give the reranker the rest of the section


@dataclass
class Candidates:
    ids: list[int]                      # in RRF order
    rrf: dict[int, float]
    rows: dict[int, dict]
    context: dict[int, str]             # chunk id -> other paragraphs of its section


class Searcher:
    def __init__(self, embedder: Embedder | None = None, reranker: Reranker | None = None,
                 index_path: Path = faiss_index.INDEX_PATH, config: SearchConfig | None = None):
        self._embedder, self._reranker, self.index_path = embedder, reranker, index_path
        self.config = config or SearchConfig()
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

    def candidates(self, query: str, tags: list[str]) -> Candidates:
        vec_ids = self._vector_ids(query)
        tag_filter = "AND tags && %(tags)s" if tags else ""
        with connect() as conn:
            kw_ids = [r["id"] for r in conn.execute(
                "SELECT id FROM chunks, "
                "  CAST(replace(CAST(plainto_tsquery('english', %(q)s) AS text), '&', '|') AS tsquery) AS q "
                f"WHERE tsv @@ q {tag_filter} "
                "ORDER BY ts_rank_cd(tsv, q) DESC, id LIMIT %(n)s",
                {"q": query, "tags": tags, "n": CANDIDATES}).fetchall()]
            rows = {r["id"]: r for r in conn.execute(
                "SELECT c.id, c.doc_id, c.section, c.heading, c.page, c.text, c.tags, d.title "
                "FROM chunks c JOIN documents d USING (doc_id) "
                "WHERE c.id = ANY(%(ids)s) " + ("AND c.tags && %(tags)s" if tags else ""),
                {"ids": list(set(vec_ids) | set(kw_ids)), "tags": tags}).fetchall()}

            vec_ids = [i for i in vec_ids if i in rows]       # tag filter for vectors
            rrf: dict[int, float] = {}
            for ranked in (vec_ids, kw_ids):
                for rank, cid in enumerate(ranked):
                    rrf[cid] = rrf.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
            ids = sorted(rrf, key=lambda c: (-rrf[c], c))[:RERANK_TOP]

            context: dict[int, str] = {}
            if self.config.section_context and ids:
                sib = conn.execute(
                    "SELECT a.id AS cid, string_agg(b.section || ' ' || b.text, ' ' ORDER BY b.id) AS ctx "
                    "FROM chunks a JOIN chunks b ON b.doc_id = a.doc_id AND b.heading = a.heading AND b.id <> a.id "
                    "WHERE a.id = ANY(%(ids)s) GROUP BY a.id", {"ids": ids}).fetchall()
                context = {r["cid"]: r["ctx"][:CONTEXT_CHARS] for r in sib}
        return Candidates(ids=ids, rrf=rrf, rows=rows, context=context)

    def passage(self, c: Candidates, cid: int) -> str:
        r = c.rows[cid]
        text = passage_text(r["title"], r["heading"], r["section"], r["text"])
        if self.config.section_context and c.context.get(cid):
            text += f" (Same section: {c.context[cid]})"
        return text

    def rank(self, c: Candidates, rerank_scores: list[float]) -> tuple[list[int], dict[int, float]]:
        """Blend reranker scores with RRF. Both are min-max normalised over the candidates."""
        w = self.config.rerank_weight

        def norm(values: list[float]) -> list[float]:
            lo, hi = min(values), max(values)
            return [(v - lo) / (hi - lo) if hi > lo else 1.0 for v in values]

        rr = norm(rerank_scores)
        fu = norm([c.rrf[i] for i in c.ids])
        final = [w * a + (1 - w) * b for a, b in zip(rr, fu)]
        order = sorted(range(len(c.ids)), key=lambda i: (-final[i], i))
        return [c.ids[i] for i in order], {c.ids[i]: final[i] for i in order}

    def search(self, query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
        if not query.strip():
            return []
        c = self.candidates(query, tags)
        if not c.ids:
            return []
        reranker = self._reranker or default_reranker()
        scores = reranker.score(query, [self.passage(c, i) for i in c.ids])
        ordered, final = self.rank(c, scores)
        results = []
        for cid in ordered[:k]:
            r = c.rows[cid]
            quote = r["text"] if len(r["text"]) <= QUOTE_CHARS else r["text"][:QUOTE_CHARS].rsplit(" ", 1)[0] + " ..."
            results.append(SearchResult(
                text=f"{r['heading']}: {r['section']} {r['text']}",
                score=float(final[cid]),
                citation=Citation(doc_id=r["doc_id"], section=r["section"], page=r["page"], quote=quote)))
        return results


_default: Searcher | None = None


def _searcher() -> Searcher:
    global _default
    if _default is None:
        _default = Searcher()
    return _default


def search(query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
    return _searcher().search(query, tags, k)


def procedure(query: str, tags: list[str]) -> list[SearchResult]:
    """The section that best matches, whole and in document order, as steps to follow.
    A list of separate best matches would mix lines from different procedures."""
    best = search(query, tags, 1)
    if not best:
        return []
    c = best[0].citation
    with connect() as conn:
        rows = conn.execute(
            "SELECT doc_id, section, page, text FROM chunks WHERE doc_id = %(d)s AND heading = "
            "(SELECT heading FROM chunks WHERE doc_id = %(d)s AND section = %(s)s ORDER BY id LIMIT 1) ORDER BY id",
            {"d": c.doc_id, "s": c.section}).fetchall()
    return [SearchResult(text=r["text"], score=best[0].score,
                         citation=Citation(doc_id=r["doc_id"], section=r["section"], page=r["page"],
                                           quote=r["text"][:QUOTE_CHARS])) for r in rows]


def warm_up() -> None:
    """Load both models and the index now, so the first real search does not
    wait for them (about a minute on the laptop's CPU). Needs no database."""
    s = _searcher()
    s._vector_ids("warm up")
    (s._reranker or default_reranker()).score("warm up", ["warm up"])
