"""The 10-question search eval with the real CPU models (e5-base, bge-reranker-base).

Slow: downloads the models on first run. Skipped unless RUN_SEARCH_EVAL=1 and
a database is available.  RUN_SEARCH_EVAL=1 pytest tests/test_search_eval.py
"""

import os
from pathlib import Path

import pytest

from knowledge.evaluate import TARGET, run
from knowledge.ingest import ingest
from knowledge.search import Searcher

pytestmark = pytest.mark.skipif(os.environ.get("RUN_SEARCH_EVAL") != "1", reason="set RUN_SEARCH_EVAL=1")

SAMPLES = sorted((Path(__file__).parents[1] / "docs" / "samples").glob("*.pdf"))


def test_search_eval_meets_target(db, tmp_path):
    path = tmp_path / "chunks.faiss"
    ingest(SAMPLES, index_path=path)
    searcher = Searcher(index_path=path)
    correct, total = run(searcher)
    assert searcher.mode == "hybrid"
    assert correct >= TARGET, f"{correct}/{total}"
