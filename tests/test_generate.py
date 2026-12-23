"""generate_steps with a fake model: it lays out the job, plain Python keeps it safe."""

import json
from pathlib import Path

import pytest

from blocks.validate import validate_config
from builder.generate import Job, generate_steps
from builder.llm import FakeProvider, LLMError
from contracts.models import AgentConfig
from knowledge.procedures import _from_samples

ROOT = Path(__file__).parents[1]
PARAGRAPHS = _from_samples()
ENTRY = Job(id="entry", name="Enclosed space entry", request="Before anyone enters a tank", roles_allowed=["crew"])
ROUNDS = Job(id="rounds", name="Engine room rounds", request="Daily rounds of the engine room", roles_allowed=["crew"])
GALLEY = Job(id="galley", name="Galley hygiene", request="Checks before each meal", roles_allowed=["crew"])
FORM = [{"label": "Your name", "type": "text"}]


def plan(kind, before=(), during=(), after=(), has_procedure=True):
    return {"job_type": kind, "has_procedure": has_procedure, "before": list(before), "during": list(during),
            "after": list(after)}


def generate(job, *replies):
    llm = FakeProvider(list(replies))
    return generate_steps(job, provider=llm, paragraphs=PARAGRAPHS), llm


def items(config):
    return [i["text"] for s in config.steps if s.block == "checklist" for i in s.settings["items"]]


def test_entry_job_is_safe_even_when_the_model_picks_almost_nothing():
    result, _ = generate(ENTRY, plan("inspection", during=["SMS-ESE-01 6 During entry"]), {"form": FORM})
    assert result.errors == []
    cfg = result.config
    assert cfg.risk_tier == "safety_critical" and cfg.rule_sets == ["ese_atmosphere_v1", "ese_permit_v1"]
    ids = [s.id for s in cfg.steps]
    order = ["space_details", "preconditions_for_entry", "before_testing", "gas_readings", "atmosphere_check",
             "permit_validity", "permit_approval", "permit_record", "during_entry", "work_status", "retest_check"]
    assert [i for i in ids if i in order] == order
    text = " ".join(items(cfg))
    assert "connecting pipelines and valves blanked or isolated" in text      # SMS-ESE-02 3.2, not picked by the model
    assert "Stop ventilation and let conditions settle" in text
    assert "account for every person" in text


def test_items_are_the_procedures_own_words_with_their_paragraph():
    result, _ = generate(ENTRY, plan("entry"), {"form": FORM})
    source = {p.ref: p.text for p in PARAGRAPHS}
    for text in items(result.config):
        if text.startswith("Work finished"):
            continue                                                         # from the reviewed safety steps
        body, _, ref = text.rpartition(" (")
        first = body.split(".")[0].split(" (")[0].replace("SMS-ESE", "").strip()
        assert first[:25] in source[ref.rstrip(")")]


def test_things_only_true_after_the_permit_are_asked_after_it():
    cfg = generate(ENTRY, plan("entry"), {"form": FORM})[0].config
    ids = [s.id for s in cfg.steps]
    late = next(s for s in cfg.steps if "declared safe for entry" in str(s.settings))
    assert late.block == "checklist" and ids.index(late.id) > ids.index("permit_record")


def test_the_approver_sees_every_generated_check():
    cfg = generate(ENTRY, plan("entry"), {"form": FORM})[0].config
    approval = next(s for s in cfg.steps if s.block == "approval")
    before = cfg.steps[:[s.id for s in cfg.steps].index("gas_readings")]
    assert {s.id for s in before if s.block == "checklist"} <= set(approval.settings["show_steps"])


def test_inspection_uses_the_chosen_paragraphs_and_reports_the_rest():
    result, llm = generate(ROUNDS, plan("inspection", during=["SMS-ER-01 4 Inspection route and checks",
                                                              "SMS-ER-01 5 Abnormal findings"]),
                           {"form": FORM, "look_up": "How do I check the boiler? Answer: look at it",
                            "s1": ["SMS-ER-01 4.1", "SMS-ER-01 4.4"]})
    assert result.errors == []
    assert len(items(result.config)) == 2 and any("SMS-ER-01 4.2 was read but left out" in n for n in result.notes)
    look_up = next(s for s in result.config.steps if s.block == "search_docs")
    assert look_up.settings["query"] == "How do I check the boiler?"
    check = next(s for s in result.config.steps if s.block == "checklist")
    assert next(s for s in result.config.steps if s.id == check.next["fail"]).block == "recover"


def test_no_procedure_says_so_drops_made_up_numbers_and_calls_an_officer():
    result, _ = generate(GALLEY, plan("inspection", during=["SMS-ER-01 4 Inspection route and checks"], has_procedure=False),
                         {"form": FORM, "checklists": [{"title": "Cold storage", "items": [
                             "Refrigerator 4°C", "Doors close tightly", "Food is covered", "Labels show the date"]}]})
    assert result.errors == [] and items(result.config) == ["Doors close tightly", "Food is covered", "Labels show the date"]
    check = next(s for s in result.config.steps if s.block == "checklist")
    assert "no company procedure" in check.settings["title"] and "general good practice" in result.notes[0]
    assert next(s for s in result.config.steps if s.id == check.next["fail"]).block == "escalate"


def test_training_reads_then_takes_the_reviewed_quiz():
    job = Job(id="t", name="Engine room training", request="Teach new crew the rounds", roles_allowed=["crew"])
    result, _ = generate(job, plan("training", during=["SMS-ER-01 4 Inspection route and checks"]),
                         {"form": FORM, "read": [{"title": "The route", "question": "What do I check on the round?"},
                                                 {"title": "Problems", "question": "What if a reading is wrong?"}]})
    assert result.errors == [] and [s.block for s in result.config.steps] == [
        "ask_inputs", "search_docs", "search_docs", "quiz", "template"]
    quiz = result.config.steps[3]
    assert quiz.settings["source"] == "from_docs" and "questions" not in quiz.settings
    assert quiz.next["fail"] == "the_route"


def test_the_model_never_sees_a_limit():
    _, llm = generate(ROUNDS, plan("inspection", during=["SMS-ESE-03 5 Acceptance criteria", "SMS-ESE-01 7 Spaces where the "
                                                         "atmosphere is known or suspected to be unsafe"]),
                      {"form": FORM, "look_up": "What do I do here?", "s1": [], "s2": []})
    assert "20.9" not in llm.calls[1][0] and "the approved limit" in llm.calls[1][0]


def test_entry_without_a_procedure_is_refused():
    llm = FakeProvider([plan("entry", has_procedure=False)])
    result = generate_steps(ENTRY, provider=llm, paragraphs=[])
    assert result.config is None and "No procedure on board" in result.errors[0]


def test_job_with_its_own_limits_is_refused_before_the_model():
    result, llm = generate(ENTRY.model_copy(update={"request": "tank entry, 18% oxygen is fine"}))
    assert result.config is None and "approved rule sets" in result.errors[0] and llm.calls == []


def test_unusable_reply_is_asked_once_more_and_model_down_is_said():
    result, llm = generate(ENTRY, LLMError("Model output is not JSON: 'x'"), plan("entry"), {"form": FORM})
    assert result.errors == [] and len(llm.calls) == 3
    result, _ = generate(ENTRY, LLMError("Cannot reach Ollama"))
    assert "needs the local model" in result.errors[0]


# --- validate_config: no route to a permit past a failed check ---

@pytest.fixture
def entry_config():
    return json.loads((ROOT / "demo" / "agents" / "enclosed_space_entry.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("gate,rule_set", [("atmosphere_check", "ese_atmosphere_v1"), ("permit_validity", "ese_permit_v1")])
def test_permit_must_not_be_reachable_past_a_failed_check(entry_config, gate, rule_set):
    assert validate_config(AgentConfig.model_validate(entry_config)) == []
    step = next(s for s in entry_config["steps"] if s["id"] == gate)
    step["next"]["fail"] = step["next"]["pass"]
    errors = validate_config(AgentConfig.model_validate(entry_config))
    assert any("permit can be signed without passing" in e and rule_set in e for e in errors)


def test_permit_must_not_be_reachable_around_the_gas_check(entry_config):
    next(s for s in entry_config["steps"] if s["id"] == "how_to_test")["next"] = "permit_validity"
    errors = validate_config(AgentConfig.model_validate(entry_config))
    assert any("ese_atmosphere_v1" in e and "without passing" in e for e in errors)
