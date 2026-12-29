"""Ingestion, index consistency and hybrid search. Uses the tiny HashEmbedder
so no model download is needed; the real-model eval is tests/test_search_eval.py."""

from pathlib import Path

import numpy as np
import pytest

from knowledge import index as faiss_index
from knowledge.check import check_index
from knowledge.ingest import ingest
from knowledge.models import (RERANK_BATCH, CrossEncoderReranker, HashEmbedder, IdentityReranker,
                              load_local_first)
from knowledge.parse import parse_pdf
from knowledge.search import Searcher, procedure_words
from records.db import connect

SAMPLES = sorted((Path(__file__).parents[1] / "docs" / "samples").glob("*.pdf"))


def test_parse_reads_metadata_sections_and_pages():
    d = parse_pdf(next(p for p in SAMPLES if "ese-03" in p.name))
    assert d.doc_id == "SMS-ESE-03" and "gas_testing" in d.tags and d.revision == "SAMPLE 0.1"
    by_section = {c.section: c for c in d.chunks}
    assert by_section["3.2"].heading == "3 Before testing"
    assert "Stop ventilation" in by_section["3.2"].text
    assert by_section["5.1"].page == 2
    assert all("SAMPLE, not a company SMS" not in c.text for c in d.chunks)
    assert all("ﬁ" not in c.text for c in d.chunks)   # no "fi" ligatures left


@pytest.fixture
def ingested(db, tmp_path):
    path = tmp_path / "chunks.faiss"
    stats = ingest(SAMPLES, embedder=HashEmbedder(), index_path=path)
    return path, stats


def test_ingest_index_ids_equal_chunk_ids(ingested):
    path, stats = ingested
    assert stats["documents"] == 5 and stats["chunks"] > 100
    idx, meta = faiss_index.load(path)
    with connect() as conn:
        db_ids = sorted(r["id"] for r in conn.execute("SELECT id FROM chunks").fetchall())
    assert sorted(faiss_index.ids_in(idx)) == db_ids
    assert meta == {"model": "test-hash-256", "dim": 256, "count": len(db_ids)}
    assert check_index(path, model="test-hash-256") == []


def test_check_detects_mismatch(ingested):
    path, _ = ingested
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE id = (SELECT min(id) FROM chunks)")
    problems = check_index(path, model="test-hash-256")
    assert any("count differs" in p for p in problems)
    assert any("not in chunks table" in p for p in problems)
    assert any("configured model" in p for p in check_index(path, model="other-model"))


def test_reingest_replaces_everything(ingested, tmp_path):
    path, first = ingested
    second = ingest(SAMPLES, embedder=HashEmbedder(), index_path=path)
    assert second["chunks"] == first["chunks"]
    assert check_index(path, model="test-hash-256") == []


def test_failed_embedding_rolls_back(ingested):
    path, first = ingested

    class Broken(HashEmbedder):
        def embed_passages(self, texts):
            raise RuntimeError("model crashed")

    with pytest.raises(RuntimeError):
        ingest(SAMPLES, embedder=Broken(), index_path=path)
    assert check_index(path, model="test-hash-256") == []   # old data and index intact


def test_hybrid_search_with_tags_and_citations(ingested):
    path, _ = ingested
    s = Searcher(embedder=HashEmbedder(), reranker=IdentityReranker(), index_path=path)
    results = s.search("generators load sharing exhaust temperatures", ["engine_room"], k=3)
    assert s.mode == "hybrid"
    assert results and results[0].citation.doc_id == "SMS-ER-01"
    assert results[0].citation.section == "4.2"
    assert results[0].citation.page == 1 and results[0].citation.quote
    assert all(r.citation.doc_id == "SMS-ER-01" for r in results)   # tag filter


def test_tag_filter_excludes_other_docs(ingested):
    path, _ = ingested
    s = Searcher(embedder=HashEmbedder(), reranker=IdentityReranker(), index_path=path)
    results = s.search("generators load sharing", ["enclosed_space"], k=5)
    assert all(r.citation.doc_id != "SMS-ER-01" for r in results)


def test_keyword_only_when_index_missing(ingested, tmp_path):
    s = Searcher(embedder=HashEmbedder(), reranker=IdentityReranker(), index_path=tmp_path / "none.faiss")
    results = s.search("breathing apparatus EEBD dust masks", ["enclosed_space"], k=3)
    assert s.mode == "keyword_only"
    assert results and results[0].citation.doc_id in ("SMS-ESE-01", "SMS-ESE-02")


class WordReranker:
    """Relevant only when the passage holds the word."""

    def __init__(self, word):
        self.word = word

    def score(self, query, passages):
        return [0.9 if self.word in p.lower() else 0.0001 for p in passages]


def test_question_the_documents_do_not_cover_returns_nothing(ingested):
    path, _ = ingested
    question = "should the ventilation fans run during gas testing"
    s = Searcher(embedder=HashEmbedder(), reranker=WordReranker("stop ventilation"), index_path=path)
    assert s.search(question, ["engine_room"], k=3) == []          # not covered there: nothing, not the least bad
    found = s.search(question, [], k=3)                             # all manuals: the relevant line first
    assert "stop ventilation" in found[0].text.lower()
    assert len(found) == 3                                          # low-scoring lines are still shown with it


def test_crew_words_are_searched_as_the_procedures_say_them(ingested):
    path, _ = ingested
    asked = []

    class Listening(WordReranker):
        def score(self, query, passages):
            asked.append(query)
            return super().score(query, passages)

    s = Searcher(embedder=HashEmbedder(), reranker=Listening("stop ventilation"), index_path=path)
    found = s.search("Should the Fans run during testing?", ["gas_testing"], k=3)
    assert asked == ["Should the ventilation run during testing?"]
    assert found[0].citation.section == "3.2"
    assert procedure_words("can the ventilation fans stay on?") == "can the ventilation stay on?"
    assert procedure_words("is the fanbelt worn?") == "is the fanbelt worn?"      # whole words only


class ManualReranker:
    """Fixed best score per manual, told apart by a phrase only that manual has."""

    def __init__(self, enclosed, engine):
        self.enclosed, self.engine = enclosed, engine

    def score(self, query, passages):
        return [self.engine if "engine room inspection rounds" in p.lower() else self.enclosed for p in passages]


@pytest.mark.parametrize("own, other, from_other", [
    (0.004, 0.99, True),       # weak line here, right one in the other manual
    (0.0001, 0.02, True),      # nothing here
    (0.004, 0.03, False),      # other manual only a little better: stay
    (0.7, 0.99, False),        # good answer here
    (0.0001, 0.005, None),     # unrelated to both: nothing
])
def test_own_documents_first_unless_another_is_clearly_better(ingested, own, other, from_other):
    path, _ = ingested
    s = Searcher(embedder=HashEmbedder(), reranker=ManualReranker(own, other), index_path=path)
    found = s.search_preferring("engine room rounds protective equipment", ["enclosed_space"], k=1)
    if from_other is None:
        assert found == []
    else:
        assert (found[0].citation.doc_id == "SMS-ER-01") is from_other


def test_empty_query_returns_nothing(ingested):
    path, _ = ingested
    s = Searcher(embedder=HashEmbedder(), reranker=IdentityReranker(), index_path=path)
    assert s.search("   ", ["enclosed_space"]) == []


def test_index_build_rejects_length_mismatch():
    with pytest.raises(ValueError):
        faiss_index.build([1, 2], np.zeros((1, 4), dtype="float32"))


class FakeModel:
    """Records how it was loaded; 'cached' says whether a local copy exists."""
    calls: list = []
    cached = True

    def __init__(self, name, local_files_only=False, **kwargs):
        FakeModel.calls.append(local_files_only)
        if local_files_only and not FakeModel.cached:
            raise OSError("not in the local cache")


def test_models_load_from_cache_without_the_network():
    FakeModel.calls, FakeModel.cached = [], True
    load_local_first(FakeModel, "m", device="cpu")
    assert FakeModel.calls == [True]            # cached: no download attempt


def test_models_download_only_when_not_cached():
    FakeModel.calls, FakeModel.cached = [], False
    load_local_first(FakeModel, "m", device="cpu")
    assert FakeModel.calls == [True, False]     # fresh install: one download


class FakeCrossEncoder:
    """Scores a pair by its passage length and records what it was given."""

    def predict(self, pairs, batch_size=32):
        self.pairs, self.batch_size = pairs, batch_size
        return np.array([float(len(p)) for _, p in pairs])


def test_reranker_scores_short_passages_together_but_keeps_order():
    reranker = object.__new__(CrossEncoderReranker)
    reranker.model = FakeCrossEncoder()
    passages = ["a much longer passage here", "short", "medium one"]
    scores = reranker.score("q", passages)
    assert scores == [float(len(p)) for p in passages]          # each score stays with its passage
    assert [p for _, p in reranker.model.pairs] == ["short", "medium one", "a much longer passage here"]
    assert reranker.model.batch_size == RERANK_BATCH


def test_warm_up_loads_the_reranker_without_a_database(monkeypatch, tmp_path):
    import knowledge.search as ks
    used = []

    class Recorder(IdentityReranker):
        def score(self, query, passages):
            used.append(query)
            return super().score(query, passages)

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(ks, "_default", Searcher(embedder=HashEmbedder(), reranker=Recorder(),
                                                 index_path=tmp_path / "none.faiss"))
    ks.warm_up()                                   # no index, no database: must not raise
    assert used == ["warm up"]
