"""Run the search eval set against the live index.

Run:  python -m knowledge.evaluate   (exit code 1 below the target)
"""

import sys
from pathlib import Path

import yaml

from knowledge.search import Searcher

EVAL_SET = Path(__file__).with_name("eval_set.yaml")
TARGET = 9


def is_correct(doc_id: str, section: str, expect: list[dict]) -> bool:
    return any(doc_id == e["doc_id"] and (section == e["section"] or section.startswith(e["section"] + "."))
               for e in expect)


def run(searcher: Searcher | None = None, verbose: bool = True) -> tuple[int, int]:
    searcher = searcher or Searcher()
    questions = yaml.safe_load(EVAL_SET.read_text(encoding="utf-8"))["questions"]
    correct = 0
    for item in questions:
        results = searcher.search(item["q"], item["tags"], k=3)
        top = results[0].citation if results else None
        ok = bool(top) and is_correct(top.doc_id, top.section, item["expect"])
        correct += ok
        if verbose:
            got = f"{top.doc_id} §{top.section}" if top else "nothing"
            want = " or ".join(f"{e['doc_id']} §{e['section']}" for e in item["expect"])
            print(f"{'PASS' if ok else 'FAIL'}  {item['q']}\n      got {got}; want {want}")
    if verbose:
        print(f"\n{correct}/{len(questions)} correct (target {TARGET}); search mode: {searcher.mode}")
    return correct, len(questions)


if __name__ == "__main__":
    c, _ = run()
    sys.exit(0 if c >= TARGET else 1)
