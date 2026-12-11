"""Compare search settings on the DEV set (knowledge/eval_dev.yaml) only.

Grid, fixed before any dev results were seen:
  rerank_weight in {0, 0.3, 0.5, 0.7, 1.0}  x  section_context in {off, on}
Pick rule, also fixed in advance: highest dev score; ties go to the smaller
change from the M1 baseline (context off before on, then weight nearest 1.0).
The test set is run once afterwards with the chosen setting.

Run (needs an ingested index):  python -m knowledge.tune
"""

from pathlib import Path

import yaml

from knowledge.evaluate import is_correct
from knowledge.models import default_reranker
from knowledge.search import Searcher, SearchConfig

DEV = Path(__file__).with_name("eval_dev.yaml")
WEIGHTS = (0.0, 0.3, 0.5, 0.7, 1.0)


def grid(searcher_factory=Searcher, path: Path = DEV, verbose: bool = True) -> list[tuple[int, SearchConfig]]:
    questions = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    probe = searcher_factory(config=SearchConfig(section_context=True))
    reranker = default_reranker()
    prepared = []
    for q in questions:                       # rerank each question once per context mode
        c = probe.candidates(q["q"], q["tags"])
        plain = Searcher(config=SearchConfig(section_context=False))
        with_ctx = probe
        prepared.append((q, c, {False: reranker.score(q["q"], [plain.passage(c, i) for i in c.ids]),
                                True: reranker.score(q["q"], [with_ctx.passage(c, i) for i in c.ids])}))
    results = []
    for ctx in (False, True):
        for w in WEIGHTS:
            cfg = SearchConfig(rerank_weight=w, section_context=ctx)
            s, correct, misses = Searcher(config=cfg), 0, []
            for q, c, scores in prepared:
                ordered, _ = s.rank(c, scores[ctx])
                top = c.rows[ordered[0]]
                ok = is_correct(top["doc_id"], top["section"], q["expect"])
                correct += ok
                if not ok:
                    misses.append(f"{q['q'][:50]} -> {top['doc_id']} §{top['section']}")
            results.append((correct, cfg))
            if verbose:
                print(f"context={'on ' if ctx else 'off'} weight={w:.1f}: {correct}/{len(prepared)}")
                for m in misses:
                    print("      miss:", m)
    return results


def pick(results: list[tuple[int, SearchConfig]]) -> SearchConfig:
    best = max(score for score, _ in results)
    tied = [cfg for score, cfg in results if score == best]
    return sorted(tied, key=lambda c: (c.section_context, abs(1.0 - c.rerank_weight)))[0]


if __name__ == "__main__":
    res = grid()
    print("\nchosen:", pick(res))
