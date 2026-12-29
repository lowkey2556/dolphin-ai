"""quick_build with a fake model: the pattern is ours, and the model never writes a dangerous job."""

import pytest
import yaml

from blocks.validate import validate_config
from builder.build import EXAMPLE_CONFIG
from builder.llm import FakeProvider, LLMError
from builder.quick import quick_build
from fakeruntime.runner import FakeRuntime

ITEMS = ["Surfaces are clean", "Bins are empty", "Hand wash basin has soap", "Fridge door closes"]


def reply(kind="checklist", name="Galley hygiene check", items=ITEMS):
    return {"kind": kind, "name": name, "items": items}


def quick(request, *replies):
    model = FakeProvider(list(replies))
    return quick_build(request, provider=model, allow_draft_rule_sets=True), model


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
