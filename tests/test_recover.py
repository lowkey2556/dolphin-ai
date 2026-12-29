"""The recover block: follow the procedure's steps, or refer the problem to an officer."""

from pathlib import Path

import pytest
import yaml

from blocks.library import Recover
from blocks.validate import validate_config
from contracts.models import AgentConfig, Citation, RunState, SearchResult
from knowledge import search as search_module
from knowledge.ingest import ingest
from knowledge.models import HashEmbedder, IdentityReranker

ROOT = Path(__file__).parents[1]
SETTINGS = {"title": "NO-GO", "procedure": {"query": "If the readings fail", "tags": ["gas_testing"]}}


def found(query, tags):
    return [SearchResult(text="Ventilate further.", score=1, citation=Citation(
        doc_id="SMS-ESE-03", section="6.1", page=2, quote="Ventilate further."))]


def state(event=None, prompt=None):
    return RunState(run_id="r", agent_id="a", user_id="1", user_roles=["crew"], step_id="fix",
                    outputs={}, event=event, prompt=prompt or {})


def test_shows_the_steps_then_records_what_was_done():
    block = Recover(procedure_fn=found)
    shown = block.run(SETTINGS, state())
    assert shown.outcome == "waiting" and shown.output["steps"][0]["text"] == "Ventilate further."
    done = Recover(procedure_fn=lambda q, t: pytest.fail("searched again")).run(
        SETTINGS, state({"choice": "steps"}, shown.output))
    assert done.outcome == "pass" and done.output["steps"] == shown.output["steps"]
    assert done.citations[0].section == "6.1"


def test_refer_goes_to_the_officer_without_searching():
    out = Recover(procedure_fn=lambda q, t: pytest.fail("searched")).run(
        SETTINGS, state({"choice": "refer", "comment": "fan broken"}))
    assert out.outcome == "fail" and out.output == {"choice": "refer", "comment": "fan broken"}


def broken(query, tags):
    raise RuntimeError("database down")


@pytest.mark.parametrize("lookup", [lambda q, t: [], broken])
def test_without_a_document_only_referring_is_possible(lookup):
    block = Recover(procedure_fn=lookup)
    shown = block.run(SETTINGS, state())
    assert shown.output["steps"] == [] and "Refer it to an officer" in shown.message
    assert block.run(SETTINGS, state({"choice": "steps"}, shown.output)).outcome == "waiting"
    assert block.run(SETTINGS, state({"choice": "refer"}, shown.output)).outcome == "fail"


def config(**nexts):
    data = yaml.safe_load((ROOT / "configs" / "ese_entry_m1.yaml").read_text(encoding="utf-8"))
    for step in data["steps"]:
        step["next"] = nexts.get(step["id"], step["next"])
    return AgentConfig.model_validate(data)


@pytest.mark.parametrize("target", ["permit_validity", "permit_record", "work_status"])
def test_recovery_can_not_skip_the_failed_check(target):
    errors = validate_config(config(fix_atmosphere={"pass": target, "fail": "escalate_officer"}))
    assert any("'atmosphere_check', the check that failed" in e for e in errors)


def test_recovery_needs_both_branches_and_an_escalation():
    assert validate_config(config()) == []
    assert any("recover needs next" in e for e in validate_config(config(fix_atmosphere="gas_readings")))
    errors = validate_config(config(fix_atmosphere={"pass": "gas_readings", "fail": "permit_record"}))
    assert any("must go to an escalate step" in e for e in errors)


@pytest.mark.parametrize("target", ["fix_atmosphere", "gas_readings", "retest_due"])
def test_a_failed_gas_test_must_alert_an_officer(target):
    """Straight to the recovery steps, to a new test, or to an alert nobody has to acknowledge."""
    errors = validate_config(config(atmosphere_check={"pass": "permit_validity", "fail": target}))
    assert any("a failed gas test ('fail') must go to an escalate step" in e for e in errors)


@pytest.mark.parametrize("step,section", [("fix_preconditions", ("SMS-ESE-01", "5.2")), ("fix_atmosphere", ("SMS-ESE-03", "6.1")),
                                          ("gas_alert", ("SMS-ESE-03", "6.1")),
                                          ("fix_permit", ("SMS-ESE-02", "1.2")), ("evacuate", ("SMS-ESE-04", "3.1"))])
def test_sample_documents_answer_each_step(db, tmp_path, monkeypatch, step, section):
    """Whole section, in document order. Uses the test embedder, not the real model."""
    index = tmp_path / "chunks.faiss"
    ingest(sorted((ROOT / "docs" / "samples").glob("*.pdf")), embedder=HashEmbedder(), index_path=index)
    monkeypatch.setattr(search_module, "_default",
                        search_module.Searcher(HashEmbedder(), IdentityReranker(), index))
    settings = next(s for s in config().steps if s.id == step).settings["procedure"]
    hits = [(r.citation.doc_id, r.citation.section) for r in search_module.procedure(**settings)]
    assert section in hits and len({doc for doc, _ in hits}) == 1
    assert hits == sorted(hits, key=lambda h: [int(n) for n in h[1].split(".")])
    assert search_module.procedure("lifeboat defect", ["lifeboat"]) == []


def test_checklist_items_come_from_the_section_that_lists_the_checks(db, tmp_path, monkeypatch):
    index = tmp_path / "chunks.faiss"
    ingest(sorted((ROOT / "docs" / "samples").glob("*.pdf")), embedder=HashEmbedder(), index_path=index)

    class Scores:                       # the real reranker's best score for a job a manual covers, and one it doesn't
        name, best = "fake", 0.8

        def score(self, query, passages):
            return [self.best / (i + 1) for i in range(len(passages))]
    monkeypatch.setattr(search_module, "_default", search_module.Searcher(HashEmbedder(), Scores(), index))
    lines = [r.citation.section for r in search_module.checks("Engine room inspection rounds check")]
    assert {"4.1", "4.8"} <= set(lines) and all(s.startswith("4") for s in lines)
    Scores.best = 0.02
    assert search_module.checks("Weekly lifeboat inspection") == []
