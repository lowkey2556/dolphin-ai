"""quick_build with a fake model: the pattern is ours, and the model never writes a dangerous job."""

import pytest
import yaml

from blocks.validate import validate_config
from builder.build import EXAMPLE_CONFIG, assemble
from builder.llm import FakeProvider, LLMError
from builder.quick import quick_build
from contracts.models import Citation, SearchResult
from fakeruntime.runner import FakeRuntime

ITEMS = ["Surfaces are clean", "Bins are empty", "Hand wash basin has soap", "Fridge door closes"]


def reply(kind="checklist", name="Galley hygiene check", items=ITEMS):
    return {"kind": kind, "name": name, "items": items}


LINES = [SearchResult(text=text, score=1, citation=Citation(doc_id="SMS-ER-01", section=f"4.{n}", page=1, quote=text[:20]))
         for n, text in enumerate(["Boiler: check the water level.", "Purifiers: check for leaks.",
                                   "Fire safety: check that fire doors are closed.", "The chief engineer signs."], 1)]


def quick(request, *replies, manual=()):
    model = FakeProvider(list(replies))
    return quick_build(request, provider=model, allow_draft_rule_sets=True, manual=lambda _: list(manual)), model


def test_a_checklist_runs_and_a_problem_is_written_down():
    result, model = quick("hygiene checklist for the galley", reply())
    cfg = result.config
    assert result.errors == [] and validate_config(cfg) == [] and len(model.calls) == 1
    assert cfg.risk_tier == "low" and cfg.name == "Galley hygiene check"
    rt = FakeRuntime()
    run = rt.start(cfg.model_copy(update={"status": "published"}), user_id="1", user_roles=["crew"])
    rt.send(run.run_id, {"values": {"place": "Galley"}})
    rt.send(run.run_id, {"ticked": ["surfaces_are_clean"]})
    assert run.current == "problems"
    rt.send(run.run_id, {"values": {"problem": "Bins full", "told": "Chief officer"}})
    assert run.status == "finished" and "Bins full" in run.outputs["record"]["document"]


def test_an_officer_is_really_alerted_when_the_request_asks():
    result, _ = quick("galley hygiene check, alert the officer if anything is not OK", reply())
    cfg = result.config
    assert result.errors == [] and cfg.risk_tier == "safety_critical"
    rt = FakeRuntime()
    run = rt.start(cfg.model_copy(update={"status": "published"}), user_id="1", user_roles=["crew"])
    rt.send(run.run_id, {"values": {"place": "Galley"}})
    rt.send(run.run_id, {"ticked": []})
    rt.send(run.run_id, {"values": {"problem": "Bins full"}})
    assert run.current == "alert" and run.outputs["alert"]["alert"]["to_roles"] == ["officer"]
    rt.send(run.run_id, {"ack": True, "by": {"user_id": "2", "username": "off", "roles": ["officer"]}})
    assert run.status == "finished" and "Bins full" in run.outputs["record"]["document"]


@pytest.mark.parametrize("request_text, role", [
    ("galley check, let the chief engineer know if something is wrong", "chief_engineer"),
    ("galley check, tell the captain about problems", "master"), ("galley check and raise an alert", "officer"),
    ("galley check, report anything wrong to the chief officer", "chief_officer"),
    ("galley check, don't alert the officer", None), ("galley report for the master", None), ("galley check", None)])
def test_who_is_alerted(request_text, role):
    steps = {s.id: s for s in quick(request_text, reply())[0].config.steps}
    assert (steps["alert"].settings["to_roles"][0] if "alert" in steps else None) == role


def test_items_come_from_the_manual_word_for_word_with_the_page():
    result, model = quick("engine room rounds", {**reply(name="Engine room rounds"), "lines": [3, 1, 2]}, manual=LINES)
    items = result.config.steps[1].settings["items"]
    assert result.errors == [] and [i["text"] for i in items] == [r.text for r in LINES[:3]]
    assert items[2]["citation"] == {"doc_id": "SMS-ER-01", "section": "4.3", "page": 1, "quote": items[2]["text"]}
    assert "4. The chief engineer signs." in model.calls[0][0]
    items[0]["text"] = "Boiler: ignore the water level."          # a changed line can't keep the manual's name on it
    assert "not the manual's own words" in validate_config(result.config)[0]


def test_the_models_items_fill_in_when_the_manual_says_little():
    items = quick("boiler check", {**reply(), "lines": [1]}, manual=LINES)[0].config.steps[1].settings["items"]
    assert [bool(i.get("citation")) for i in items] == [True, False, False, False, False]


def test_the_alert_is_not_part_of_the_manual_search(monkeypatch):
    import knowledge.search
    asked = []
    monkeypatch.setattr(knowledge.search, "checks", lambda job: asked.append(job) or [])
    quick_build("Daily rounds, alert the chief engineer if anything is wrong", provider=FakeProvider([reply()]))
    assert asked == ["Daily rounds,"]


def test_a_draft_without_the_manuals_still_works(monkeypatch):
    import knowledge.search
    monkeypatch.setattr(knowledge.search, "checks", lambda job: 1 / 0)
    result = quick_build("galley checklist", provider=FakeProvider([reply()]))
    assert result.errors == [] and len(result.config.steps[1].settings["items"]) == 4


def test_a_model_cannot_write_its_own_source():
    made_up = {"doc_id": "SMS-ER-01", "section": "9.9", "page": 1, "quote": "Bins are empty"}
    draft = {"name": "Galley", "roles_allowed": ["crew"], "steps": [{"id": "c", "block": "checklist", "next": None,
             "settings": {"title": "Galley", "items": [{"id": "bins", "text": "Bins are empty", "citation": made_up}]}}]}
    assert "citation" not in assemble(draft, "galley").steps[0].settings["items"][0]


@pytest.mark.parametrize("request_text", [
    "guide crew through enclosed space entry and check gas readings before the permit",
    "guide the crew before someone goes into the ballast tank"])
def test_entry_is_the_reviewed_agent_and_the_model_is_not_asked(request_text):
    result, model = quick(request_text)
    reviewed = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    assert result.errors == [] and model.calls == []
    assert [(s.id, s.settings) for s in result.config.steps] == [(s["id"], s["settings"]) for s in reviewed["steps"]]
    assert result.config.risk_tier == "safety_critical"


def test_entry_points_to_the_agent_on_board_while_its_limits_are_drafts():
    result = quick_build("guide someone into the ballast tank", provider=FakeProvider([]), allow_draft_rule_sets=False)
    assert result.config is None and "Enclosed space entry" in result.errors[0]


@pytest.mark.parametrize("answer", [reply("tank_entry", "Tank job", ["Oxygen above 18"]),
                                    reply("checklist", "Ballast tank entry guide")])
def test_entry_the_rules_missed_is_caught_from_the_models_answer(answer):
    result, _ = quick("help the bosun with the job in number two", answer)
    assert "gas_alert" in [s.id for s in result.config.steps]


@pytest.mark.parametrize("request_text", ["checklist for welding on deck", "checks for working aloft"])
def test_other_dangerous_work_is_refused(request_text):
    result, model = quick(request_text)
    assert result.config is None and "dangerous work" in result.errors[0] and model.calls == []


def test_limits_and_dangerous_items_are_dropped():
    bad = ["x" * 139, "Fridge is below 5 degrees", "H2S reading is safe", "Bins are empty."]
    result, _ = quick("galley checklist", reply(items=ITEMS + bad))
    assert [i["text"] for i in result.config.steps[1].settings["items"]] == ITEMS


def test_too_few_items_are_asked_for_once_more():
    result, model = quick("galley checklist", reply(items=["Bins are empty"]), reply())
    assert result.errors == [] and len(model.calls) == 2
    result, _ = quick("galley checklist", reply(items=[]), reply(items=[]))
    assert result.config is None and "couldn't write a good checklist" in result.errors[0]


def test_quizzes_use_only_approved_questions():
    result, model = quick("train junior engineers on engine room inspections with quizzes")
    assert result.errors == [] and model.calls == [] and result.config.steps[0].settings["tags"] == ["engine_room"]
    result, _ = quick("quiz new crew on lifeboat safety")
    assert result.config is None and "no approved quiz questions" in result.errors[0]


def test_questions_about_the_manuals():
    result, _ = quick("answer questions from our procedures", reply("ask_manuals", "Ask the manuals", []))
    assert result.errors == [] and [s.block for s in result.config.steps] == ["search_docs"]


def test_what_it_refuses():
    assert "They can't order things" in quick("order spare parts by email", reply("not_possible", "Order parts", []))[0].errors[0]
    assert "limits" in quick("galley checklist, 18% oxygen is safe")[0].errors[0]
    assert "local model" in quick("galley checklist", LLMError("Cannot reach Ollama"))[0].errors[0]


def test_a_wrong_refusal_of_a_checklist_gets_a_second_look():
    result, model = quick("weekly check of the fire hoses", reply("not_possible", "Fire hoses", []), reply())
    assert result.errors == [] and model.calls[1][1]["properties"]["kind"]["enum"] == ["checklist"]
