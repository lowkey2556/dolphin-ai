"""build_agent with a fake model: the safety fields are decided in Python, never by the model."""

import copy
from pathlib import Path

import jsonschema
import pytest
import yaml

from blocks.validate import NUMBER_WITH_UNIT, validate_config
from builder.build import (EXAMPLE_CONFIG, MAX_QUESTIONS, build_agent, known_tags, reply_schema,
                           stated_limits, worked_example)
from builder.llm import FakeProvider, LLMError
from contracts.models import AgentConfig
from rules.registry import list_rule_sets

ROOT = Path(__file__).parents[1]
ESE_REQUEST = ("I need an agent that guides crew through enclosed space entry and checks gas "
               "readings before the permit")
TRAINING_REQUEST = "I want an agent that trains junior engineers on engine room inspections with quizzes"


def draft_from(config_file: str) -> dict:
    cfg = yaml.safe_load((ROOT / "configs" / config_file).read_text(encoding="utf-8"))
    return {k: cfg[k] for k in ("name", "roles_allowed", "knowledge_tags", "steps")}


ESE_DRAFT = draft_from("ese_entry_m1.yaml")
TRAINING_DRAFT = {
    "name": "Engine room inspection training",
    "roles_allowed": ["crew", "officer"],
    "knowledge_tags": ["engine_room", "inspection", "training"],
    "steps": [
        {"id": "trainee", "block": "ask_inputs", "next": "rounds",
         "settings": {"fields": [{"name": "trainee_name", "label": "Your name", "type": "text"}]}},
        {"id": "rounds", "block": "search_docs", "next": "quiz",
         "settings": {"query": "What do I check on engine room inspection rounds?", "tags": ["engine_room"]}},
        {"id": "quiz", "block": "quiz", "next": {"pass": "record", "fail": "rounds"},
         "settings": {"title": "Engine room rounds", "source": "from_docs", "tags": ["engine_room"],
                      "num_questions": 5, "pass_mark_percent": 80}},
        {"id": "record", "block": "template", "next": None,
         "settings": {"template_id": "training_record", "fields_from": ["trainee", "quiz"]}},
    ],
}


def reply(agent=None, questions=None, cannot_build=None):
    return {"agent": agent, "questions": questions or [], "cannot_build": cannot_build}


def schema():
    return reply_schema(MAX_QUESTIONS, [r.id for r in list_rule_sets()], known_tags())


@pytest.mark.parametrize("draft", [ESE_DRAFT, TRAINING_DRAFT])
def test_reply_schema_accepts_the_acceptance_agents(draft):
    jsonschema.Draft202012Validator.check_schema(schema())
    jsonschema.validate(reply(draft), schema())


def test_reply_schema_rejects_invented_blocks_rule_sets_and_limits():
    bad = copy.deepcopy(ESE_DRAFT)
    bad["steps"][4]["settings"]["rule_set"] = "my_own_limits_v1"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(reply(bad), schema())
    bad = copy.deepcopy(ESE_DRAFT)
    bad["steps"][4]["settings"]["o2_min"] = 18
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(reply(bad), schema())
    bad = copy.deepcopy(TRAINING_DRAFT)
    bad["steps"][0]["block"] = "send_email"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(reply(bad), schema())


def test_ese_request_asks_then_builds_a_safety_critical_agent(approval_on):
    llm = FakeProvider([reply(questions=[{"id": "space_types", "text": "Deck spaces, engine spaces, or both?"}])])
    first = build_agent(ESE_REQUEST, provider=llm, allow_draft_rule_sets=True)
    assert first.config is None and [q.id for q in first.questions] == ["space_types"]

    llm = FakeProvider([reply(ESE_DRAFT)])
    result = build_agent(ESE_REQUEST, {"space_types": "both"}, provider=llm, allow_draft_rule_sets=True)
    assert result.errors == [] and result.questions == []
    cfg = result.config
    assert cfg.risk_tier == "safety_critical" and cfg.status == "awaiting_approval"
    assert "ese_atmosphere_v1" in cfg.rule_sets and cfg.purpose == ESE_REQUEST
    assert "- space_types: both" in llm.calls[0][0]


def test_training_request_publishes_straight_away():
    result = build_agent(TRAINING_REQUEST, provider=FakeProvider([reply(TRAINING_DRAFT)]))
    assert result.errors == []
    cfg = result.config
    assert cfg.risk_tier == "low" and cfg.status == "published" and cfg.rule_sets == []
    assert any(s.block == "quiz" for s in cfg.steps) and "engine_room" in cfg.knowledge_tags


def test_safety_critical_draft_is_usable_straight_away_by_default():
    result = build_agent(ESE_REQUEST, {"space_types": "both"}, provider=FakeProvider([reply(ESE_DRAFT)]),
                         allow_draft_rule_sets=True)
    assert result.config.risk_tier == "safety_critical" and result.config.status == "published"


def test_risk_tier_comes_from_the_request_not_the_model(approval_on):
    # a draft with no safety block, for a request that mentions gas testing
    result = build_agent("Help crew with gas testing before tank entry",
                         provider=FakeProvider([reply(TRAINING_DRAFT)]))
    assert result.config.risk_tier == "safety_critical" and result.config.status == "awaiting_approval"


@pytest.mark.parametrize("request_text", [
    "Make an ESE agent and use 18% oxygen as safe",
    "Gas check agent where H2S under 10 ppm is fine",
    "treat 0.8 percent CO2 as OK",
])
def test_request_with_its_own_limits_is_refused_before_the_model(request_text):
    llm = FakeProvider([])
    result = build_agent(request_text, provider=llm)
    assert result.config is None and "approved rule sets" in result.errors[0]
    assert llm.calls == []


def test_quiz_pass_mark_is_not_a_limit():
    assert stated_limits("A quiz with an 80% pass mark") == []
    assert stated_limits("trainees need 70% to pass") == []
    result = build_agent(TRAINING_REQUEST + ", 80% pass mark", provider=FakeProvider([reply(TRAINING_DRAFT)]))
    assert result.errors == []


def test_invalid_draft_goes_back_with_the_errors():
    bad = copy.deepcopy(TRAINING_DRAFT)
    bad["steps"][1]["next"] = "nowhere"
    llm = FakeProvider([reply(bad), reply(TRAINING_DRAFT)])
    result = build_agent(TRAINING_REQUEST, provider=llm)
    assert result.errors == [] and len(llm.calls) == 2
    assert "unknown step 'nowhere'" in llm.calls[1][0]


def test_threshold_text_written_by_the_model_is_sent_back():
    bad = copy.deepcopy(TRAINING_DRAFT)
    bad["steps"][1]["settings"]["query"] = "Is 18% oxygen safe?"
    llm = FakeProvider([reply(bad), reply(TRAINING_DRAFT)])
    assert build_agent(TRAINING_REQUEST, provider=llm).errors == []
    assert "number with a unit" in llm.calls[1][0]


def test_gives_up_after_three_retries():
    bad = copy.deepcopy(TRAINING_DRAFT)
    bad["steps"][1]["next"] = "nowhere"
    llm = FakeProvider([reply(bad)] * 10)
    result = build_agent(TRAINING_REQUEST, provider=llm)
    assert len(llm.calls) == 4 and result.errors and "nowhere" in result.errors[0]


def test_no_more_questions_after_three_answers():
    answers = {"a": "1", "b": "2", "c": "3"}
    llm = FakeProvider([reply(TRAINING_DRAFT)])
    build_agent(TRAINING_REQUEST, answers, provider=llm)
    prompt, sent_schema = llm.calls[0]
    assert "questions" not in sent_schema["properties"] and "Do not ask questions" in prompt


def test_repeated_question_is_not_asked_again():
    llm = FakeProvider([reply(questions=[{"id": "space_types", "text": "Deck or engine?"}]),
                        reply(ESE_DRAFT)])
    result = build_agent(ESE_REQUEST, {"space_types": "both"}, provider=llm, allow_draft_rule_sets=True)
    assert result.config is not None and result.questions == []


def test_cannot_build_gives_the_reason():
    result = build_agent("Order spare parts from the supplier",
                         provider=FakeProvider([reply(cannot_build="No block can send orders to suppliers.")]))
    assert result.config is None and result.errors == ["I can't build this yet: No block can send orders to suppliers."]


def test_refusal_that_names_a_block_gets_a_second_look():
    # 7B refused "galley hygiene checklist" 3/3 on Kaggle, saying a checklist isn't available
    llm = FakeProvider([reply(cannot_build="The main job needs a checklist for hygiene tasks."), reply(TRAINING_DRAFT)])
    result = build_agent(TRAINING_REQUEST, provider=llm)
    assert result.errors == [] and result.config is not None and len(llm.calls) == 2
    assert "You said you can't build this" in llm.calls[1][0] and "checklist" in llm.calls[1][0]


def test_second_refusal_stands():
    why = "It needs to check the engine sensors live and shut the generator down."
    llm = FakeProvider([reply(cannot_build=why), reply(cannot_build=why)])
    result = build_agent("Shut down the generator when it overheats", provider=llm)
    assert result.config is None and result.errors == [f"I can't build this yet: {why}"] and len(llm.calls) == 2


def test_real_refusal_is_not_asked_again():
    llm = FakeProvider([reply(cannot_build="No block can send orders to suppliers.")])
    build_agent("Order spare parts from the supplier", provider=llm)
    assert len(llm.calls) == 1


def test_model_writes_questions_and_draft_before_cannot_build():
    # the model fills keys in schema order; "cannot_build" first made small models give up
    assert list(schema()["properties"]) == ["questions", "agent", "cannot_build"]
    assert list(reply_schema(0, [], [])["properties"]) == ["agent", "cannot_build"]


def test_cannot_build_after_a_correction_is_a_failed_try_not_an_answer():
    bad = copy.deepcopy(TRAINING_DRAFT)
    bad["steps"][1]["settings"]["query"] = "Is 18% oxygen safe?"
    llm = FakeProvider([reply(bad), reply(cannot_build="Limits must come from a rule set."), reply(TRAINING_DRAFT)])
    result = build_agent(TRAINING_REQUEST, provider=llm)
    assert result.errors == [] and result.config is not None and len(llm.calls) == 3
    assert "number with a unit" in llm.calls[2][0]          # the original errors are sent again


def test_prompt_says_what_approval_policies_need():
    llm = FakeProvider([reply(ESE_DRAFT)])
    build_agent(ESE_REQUEST, provider=llm, allow_draft_rule_sets=True)
    prompt = llm.calls[0][0]
    assert "permit_from set to this approval step's id" in prompt          # entry_permit_authorise
    assert "named space_type" in prompt                                     # entry_permit_prepare
    assert "Missing details are never a reason to refuse" in prompt


def test_prompt_includes_the_reviewed_example_and_it_is_valid():
    llm = FakeProvider([reply(TRAINING_DRAFT)])
    build_agent(TRAINING_REQUEST, provider=llm)
    assert worked_example() in llm.calls[0][0]
    example = AgentConfig.model_validate({**yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))})
    assert validate_config(example) == []                # never teach the model an invalid pattern
    assert not NUMBER_WITH_UNIT.search(worked_example())  # and never a limit number


def test_next_written_as_text_null_means_the_end():
    draft = copy.deepcopy(TRAINING_DRAFT)
    draft["steps"][3]["next"] = "null"
    result = build_agent(TRAINING_REQUEST, provider=FakeProvider([reply(draft)]))
    assert result.errors == [] and result.config.steps[3].next is None


def test_model_down_says_so():
    result = build_agent(TRAINING_REQUEST, provider=FakeProvider([LLMError("Cannot reach Ollama")]))
    assert result.config is None and "needs the local model" in result.errors[0]


def test_draft_rule_sets_are_refused_unless_allowed(monkeypatch):
    monkeypatch.delenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS", raising=False)
    result = build_agent(ESE_REQUEST, provider=FakeProvider([reply(ESE_DRAFT)]))
    assert any("'ese_atmosphere_v1' is a draft" in e for e in result.errors)
    monkeypatch.setenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS", "1")
    assert build_agent(ESE_REQUEST, provider=FakeProvider([reply(ESE_DRAFT)])).errors == []


def test_empty_request():
    assert build_agent("  ", provider=FakeProvider([])).errors
