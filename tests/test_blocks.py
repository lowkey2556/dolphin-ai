from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from contracts.models import RunState
from blocks.library import (Approval, AskInputs, Checklist, Escalate, Quiz, QUIZ_BANKS, RuleCheck,
                            SearchDocs, TemplateBlock, default_blocks)
from blocks.registry import list_blocks
from contracts.models import Citation, SearchResult
from knowledge.parse import parse_pdf

IN_DATE = (date.today() + timedelta(days=60)).isoformat()
GAS_FIELDS = [{"name": g, "label": g, "type": "number"} for g in ("O2", "CO2", "LFL", "H2S", "CO")]


def state(event=None, outputs=None, step="s", user="10"):
    return RunState(run_id="r1", agent_id="a1", user_id=user, user_roles=["crew"], step_id=step,
                    outputs=outputs or {}, event=event)


def test_every_spec_has_an_implementation():
    impls = default_blocks()
    assert set(impls) == {s.type for s in list_blocks()}
    assert all(impls[t].spec.type == t for t in impls)


# ask_inputs
def test_ask_inputs_waits_then_validates():
    b, settings = AskInputs(), {"fields": GAS_FIELDS}
    assert b.run(settings, state()).outcome == "waiting"
    bad = b.run(settings, state({"values": {"O2": "abc", "CO2": 0.1}}))
    assert bad.outcome == "waiting" and "O2: must be a number" in bad.message and "LFL is required" in bad.message
    good = b.run(settings, state({"values": {"O2": "20.9", "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0}}))
    assert good.outcome == "done" and good.output["values"]["O2"] == "20.9"


def test_ask_inputs_types():
    b = AskInputs()
    fields = [{"name": "ok", "label": "OK", "type": "yes_no"},
              {"name": "d", "label": "Date", "type": "date"},
              {"name": "c", "label": "C", "type": "choice", "choices": ["a", "b"]},
              {"name": "note", "label": "Note", "type": "text", "required": False}]
    out = b.run({"fields": fields}, state({"values": {"ok": "Yes", "d": "2026-12-10", "c": "b"}}))
    assert out.outcome == "done" and out.output["values"] == {"ok": True, "d": "2026-12-10", "c": "b"}
    assert b.run({"fields": fields}, state({"values": {"ok": "maybe", "d": "x", "c": "z"}})).outcome == "waiting"


# rule_check
def test_rule_check_go_and_no_go(tmp_path):
    readings = {"gas": {"values": {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0,
                                   "calibration_valid_until": IN_DATE}}}
    out = RuleCheck().run({"rule_set": "ese_atmosphere_v1", "readings_from": "gas"}, state(outputs=readings))
    assert out.outcome == "pass" and out.output["go"] is True
    # H2S at 2.5 ppm is 50% of the EH40 2020 limit (5 ppm): must be below, so NO-GO.
    readings["gas"]["values"]["H2S"] = 2.5
    out = RuleCheck().run({"rule_set": "ese_atmosphere_v1", "readings_from": "gas"}, state(outputs=readings))
    assert out.outcome == "fail" and out.message.startswith("NO-GO") and out.output["go"] is False


@pytest.mark.parametrize("valid_until,status", [
    ((date.today() + timedelta(days=2)).isoformat(), "pass"),
    ((date.today() - timedelta(days=2)).isoformat(), "fail"),       # overdue
    (None, "missing"),
    ("not a date", "missing"),
])
def test_rule_check_detector_calibration(valid_until, status):
    values = {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0, "CAL_DAYS_LEFT": 999}  # a typed count is ignored
    if valid_until is not None:
        values["calibration_valid_until"] = valid_until
    out = RuleCheck().run({"rule_set": "ese_atmosphere_v1", "readings_from": "gas"},
                          state(outputs={"gas": {"values": values}}))
    cal = next(r for r in out.output["results"] if r["rule_id"] == "detector_calibration_in_date")
    assert cal["status"] == status
    assert out.output["go"] is (status == "pass")


def test_rule_check_missing_step_and_unknown_set():
    rc = RuleCheck()
    assert rc.run({"rule_set": "ese_atmosphere_v1", "readings_from": "gas"}, state()).outcome == "fail"
    out = rc.run({"rule_set": "nope_v1", "readings_from": "gas"}, state(outputs={"gas": {"values": {}}}))
    assert out.outcome == "fail" and "Unknown rule set" in out.message


# checklist
def test_checklist():
    settings = {"title": "t", "items": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"},
                                        {"id": "c", "text": "C", "required": False}]}
    c = Checklist()
    assert c.run(settings, state()).outcome == "waiting"
    assert c.run(settings, state({"ticked": ["a", "b"]})).outcome == "pass"
    out = c.run(settings, state({"ticked": ["a", "c"]}))
    assert out.outcome == "fail" and out.output["missing"] == ["B"]


# search_docs
def fake_search(query, tags, k):
    return [SearchResult(text="t", score=1.0, citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="q"))]


def test_search_docs():
    s = SearchDocs(search_fn=fake_search)
    assert s.run({"tags": ["enclosed_space"]}, state()).outcome == "waiting"
    out = s.run({"tags": ["enclosed_space"]}, state({"question": "fans?"}))
    assert out.outcome == "done" and out.citations[0].section == "3.2"
    empty = SearchDocs(search_fn=lambda q, t, k: []).run({"tags": ["x"], "query": "q"}, state())
    assert empty.outcome == "done" and "No approved document" in empty.message


# quiz
def test_quiz_from_bank_is_stable_and_scored():
    q, settings = Quiz(), {"title": "ER", "source": "from_docs", "tags": ["engine_room"], "num_questions": 4}
    first = q.run(settings, state())
    assert first.outcome == "waiting" and len(first.output["questions"]) == 4
    assert "answer_index" not in first.output["questions"][0]            # answers not leaked
    assert q.run(settings, state()).output == first.output               # same run, same questions
    bank = {x["text"]: x for x in yaml.safe_load((QUIZ_BANKS / "engine_room.yaml").read_text(encoding="utf-8"))["questions"]}
    right = [bank[x["text"]]["answer_index"] for x in first.output["questions"]]
    out = q.run(settings, state({"answers": right}))
    assert out.outcome == "pass" and out.output["score_percent"] == 100 and len(out.citations) == 4
    wrong = q.run(settings, state({"answers": [(a + 1) % 4 for a in right]}))
    assert wrong.outcome == "fail" and wrong.output["score_percent"] == 0


def test_quiz_fixed_and_empty():
    settings = {"title": "t", "source": "fixed", "pass_mark_percent": 50,
                "questions": [{"text": "x", "choices": ["a", "b"], "answer_index": 1}]}
    assert Quiz().run(settings, state({"answers": [1]})).outcome == "pass"
    assert Quiz().run({"title": "t", "source": "from_docs", "tags": ["nothing"]}, state()).outcome == "fail"


@pytest.mark.parametrize("bank", sorted(QUIZ_BANKS.glob("*.yaml")), ids=lambda p: p.stem)
def test_quiz_bank_citations_quote_the_real_document(bank):
    samples = Path(__file__).parents[1] / "docs" / "samples"
    docs = {d.doc_id: d for d in (parse_pdf(p) for p in samples.glob("*.pdf"))}
    for q in yaml.safe_load(bank.read_text(encoding="utf-8"))["questions"]:
        assert len(q["choices"]) == 4, q["text"]           # an unquoted comma splits an answer in two
        c = q["citation"]
        chunk = next(ch for ch in docs[c["doc_id"]].chunks if ch.section == c["section"])
        assert c["quote"] in chunk.text, (c, chunk.text)
        assert c["page"] == chunk.page
        assert 0 <= q["answer_index"] < len(q["choices"])


# approval
def test_approval_roles_and_four_eyes():
    a, settings = Approval(), {"policy": "entry_permit_authorise", "subject": "Permit", "show_steps": ["gas"]}
    first = a.run(settings, state())
    assert first.outcome == "waiting" and first.output["approver_roles"] == ["master"]
    crew = {"decision": "approve", "by": {"user_id": "11", "username": "c", "roles": ["crew", "officer"]}}
    assert a.run(settings, state(crew)).outcome == "waiting"
    self_ok = {"decision": "approve", "by": {"user_id": "10", "username": "me", "roles": ["master"]}}
    assert "own request" in a.run(settings, state(self_ok)).message
    master = {"decision": "approve", "by": {"user_id": "12", "username": "m", "roles": ["master"]}}
    out = a.run(settings, state(master))
    assert out.outcome == "pass" and out.output["by"]["username"] == "m"
    assert a.run(settings, state({**master, "decision": "reject"})).outcome == "fail"


@pytest.mark.parametrize("space_type,role", [("deck", "chief_officer"), ("engine", "chief_engineer")])
def test_permit_preparer_depends_on_space(space_type, role):
    settings = {"policy": "entry_permit_prepare", "space_type_from": "details", "subject": "Permit"}
    outputs = {"details": {"values": {"space_type": space_type}}}
    other = "chief_engineer" if role == "chief_officer" else "chief_officer"
    wrong = {"decision": "approve", "by": {"user_id": "12", "username": "x", "roles": [other, "master"]}}
    right = {"decision": "approve", "by": {"user_id": "13", "username": "y", "roles": [role]}}
    assert Approval().run(settings, state(wrong, outputs=outputs)).outcome == "waiting"
    assert Approval().run(settings, state(right, outputs=outputs)).outcome == "pass"


def test_permit_preparer_unknown_space_type_never_approves():
    settings = {"policy": "entry_permit_prepare", "space_type_from": "details", "subject": "Permit"}
    anyone = {"decision": "approve", "by": {"user_id": "12", "username": "x",
                                            "roles": ["chief_officer", "chief_engineer", "master"]}}
    out = Approval().run(settings, state(anyone, outputs={"details": {"values": {}}}))
    assert out.outcome == "waiting" and "Cannot ask for approval" in out.message


# escalate and template
def test_escalate_records_alert():
    out = Escalate().run({"to_roles": ["officer"], "message": "Gas fail", "include_steps": ["gas"]},
                         state(outputs={"gas": {"values": {"O2": 19}}}))
    assert out.outcome == "done" and out.output["alert"]["context"]["gas"]["values"]["O2"] == 19


def test_template_is_fixed_and_filled():
    out = TemplateBlock().run({"template_id": "gas_test_record", "fields_from": ["gas", "missing"]},
                              state(outputs={"gas": {"values": {"O2": 20.9}}}))
    doc = out.output["document"]
    assert doc.startswith("# Gas test record") and "SAMPLE, not a company SMS" in doc
    assert "**O2**: 20.9" in doc and "_not completed_" in doc


def test_every_template_id_has_a_file_that_fills():
    from blocks.specs import TEMPLATE_IDS
    for tid in TEMPLATE_IDS:
        out = TemplateBlock().run({"template_id": tid, "fields_from": ["check"]},
                                  state(outputs={"check": {"ticked": ["seals"]}}))
        assert "SAMPLE" in out.output["document"] and "seals" in out.output["document"], tid


def test_inspection_record_for_checks():
    out = TemplateBlock().run({"template_id": "inspection_record", "fields_from": ["lifeboat"]},
                              state(outputs={"lifeboat": {"ticked": ["oars"]}}))
    assert out.output["document"].startswith("# Inspection record")
