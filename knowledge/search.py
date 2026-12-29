"""search(): Person A's implementation of the contract. Hybrid search.

1. FAISS: top candidates by cosine similarity, then kept only if the chunk
   has one of the requested tags (tags match ANY; no tags = all documents).
2. PostgreSQL full-text: OR of the query's words, ranked by ts_rank_cd.
3. Merge both lists with reciprocal rank fusion (RRF).
4. Rerank the merged top candidates with bge-reranker (CPU) and blend its
   score 50/50 with the RRF rank (both min-max normalised).
5. If the reranker finds no passage related to the question (min_relevance),
   return nothing instead of the least bad lines.
If the embedding model or index is unavailable, it runs keyword-only, so
search keeps working offline with no models.
"""

import re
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

# Everyday crew words, and the word the procedures use for the same thing.
# Without this, "should the fans run during testing?" scores below min_relevance
# although SMS-ESE-03 3.2 (stop ventilation before testing) answers it.
CREW_WORDS = [(re.compile(r"\b(?:fans?|blowers?)\b", re.IGNORECASE), "ventilation")]

CHECK = re.compile(r"\b(?:check|test|inspect)\b", re.IGNORECASE)


def procedure_words(query: str) -> str:
    """The question in the procedures' own words, for searching only."""
    for pattern, word in CREW_WORDS:
        query = pattern.sub(word, query)
    return re.sub(r"\bventilation ventilation\b", "ventilation", query, flags=re.IGNORECASE)


@dataclass(frozen=True)
class SearchConfig:
    # Chosen on the 20-question dev set (knowledge/tune.py, 2026-12-10):
    # weight 0.5 scored 19/20 vs 15/20 for reranker-only; section context
    # scored at most 17/20 and is off. Test set (eval_set.yaml): 9/10.
    rerank_weight: float = 0.5          # 1.0 = reranker only; 0.0 = RRF order only
    section_context: bool = False       # give the reranker the rest of the section
    # The best raw reranker score (0 to 1) must reach this, or nothing is returned.
    # Dev set, 2026-12-22: 19 of 20 questions reach 0.0044 or more in their own
    # manual; asked of the other manual, most stay below 0.003. It is one test for
    # the whole question, not per line: a right line can score low in crew wording
    # and must not be hidden. Words known to do that belong in CREW_WORDS.
    min_relevance: float = 0.003
    # checks: a manual covers a job only from this score. 2026-12-29: engine room jobs
    # scored 0.14 or more, jobs no manual covers (galley, lifeboat, gangway) 0.023 or less.
    min_relevance_checks: float = 0.05
    # search_preferring: other documents replace the preferred ones only when their
    # best line scores this many times better. Dev set plus 7 questions answered in
    # the other manual, 2026-12-24: 32 or more when the other manual is right, under
    # 7 when the preferred one is. They must also reach min_relevance_elsewhere, so
    # an unrelated question does not pick up a stray line from another manual.
    elsewhere_factor: float = 10.0
    min_relevance_elsewhere: float = 0.01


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

    def scored(self, query: str, tags: list[str]) -> tuple[Candidates, list[float], float]:
        """Candidates, their raw reranker scores, and the best of those (0 when none)."""
        query = procedure_words(query)
        c = self.candidates(query, tags)
        if not c.ids:
            return c, [], 0.0
        reranker = self._reranker or default_reranker()
        scores = reranker.score(query, [self.passage(c, i) for i in c.ids])
        return c, scores, max(scores)

    def search(self, query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
        if not query.strip():
            return []
        c, scores, best = self.scored(query, tags)
        # raw scores: the blended ones are only relative
        return self.results(c, scores, k) if c.ids and best >= self.config.min_relevance else []

    def search_preferring(self, query: str, prefer: list[str], k: int = 5) -> list[SearchResult]:
        """Search the documents with these tags; use all documents instead only when
        another one is clearly the better match."""
        if not prefer or not query.strip():
            return self.search(query, [], k)
        cfg = self.config
        c, scores, best = self.scored(query, prefer)
        needed = max(best * cfg.elsewhere_factor, cfg.min_relevance_elsewhere)
        if needed <= 1.0:                               # scores go up to 1, so it can still be beaten
            wide, wide_scores, wide_best = self.scored(query, [])
            if wide.ids and wide_best >= needed:
                return self.results(wide, wide_scores, k)
        return self.results(c, scores, k) if c.ids and best >= cfg.min_relevance else []

    def results(self, c: Candidates, scores: list[float], k: int) -> list[SearchResult]:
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
    return _section(best[0]) if best else []


def _section(best: SearchResult) -> list[SearchResult]:
    c = best.citation
    with connect() as conn:
        rows = conn.execute(
            "SELECT doc_id, section, page, text FROM chunks WHERE doc_id = %(d)s AND heading = "
            "(SELECT heading FROM chunks WHERE doc_id = %(d)s AND section = %(s)s ORDER BY id LIMIT 1) ORDER BY id",
            {"d": c.doc_id, "s": c.section}).fetchall()
    return [SearchResult(text=r["text"], score=best.score,
                         citation=Citation(doc_id=r["doc_id"], section=r["section"], page=r["page"],
                                           quote=r["text"][:QUOTE_CHARS])) for r in rows]


def checks(job: str) -> list[SearchResult]:
    """The section of an approved manual that lists the checks for this job, line by line.
    Nothing when no manual covers it. Of the best matches' sections, the one with most checks wins:
    "inspection for the junior engineer" also matches the section on who may do rounds."""
    s = _searcher()
    c, scores, best = s.scored(job, [])
    if not c.ids or best < s.config.min_relevance_checks:
        return []
    sections = [_section(r) for r in s.results(c, scores, 10)]
    return max(sections, key=lambda lines: sum(bool(CHECK.search(r.text)) for r in lines))


def search_preferring(query: str, prefer: list[str], k: int = 5) -> list[SearchResult]:
    return _searcher().search_preferring(query, prefer, k)


def warm_up() -> None:
    """Load both models and the index now, so the first real search does not
    wait for them (about a minute on the laptop's CPU). Needs no database."""
    s = _searcher()
    s._vector_ids("warm up")
    (s._reranker or default_reranker()).score("warm up", ["warm up"])
