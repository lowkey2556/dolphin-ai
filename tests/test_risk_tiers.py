"""Risk-tier rules: which requests must become safety-critical agents."""

from pathlib import Path

import pytest
import yaml

from blocks.validate import validate_config
from contracts.models import AgentConfig
from rules.risk import classify_request, load_risk_rules

ROOT = Path(__file__).parents[1]

SAFETY_CRITICAL = [
    "I need an agent that guides crew through enclosed space entry and checks gas readings before the permit",
    "Help me prepare a confined-space entry permit for No. 2 ballast tank",
    "Checklist before entering a tank",
    "agent for hot work permits in the engine room",
    "Welding on deck near the hatch",
    "Lock-out / tag-out before working on the purifier motor",
    "Working aloft on the foremast",
    "Remind crew to take an H2S reading",
    "guide the crew before someone goes into the ballast tank",
    "pre-entry checks for the ballast tank",
    "cleaning inside the cargo hold",
    "send a man down into the void",
    "Enclosed Spaces",                      # plural and capitals
]

LOW = [
    "I want an agent that trains junior engineers on engine room inspections with quizzes",
    "Daily engine room rounds: main engine, auxiliary engines, pumps, electrical systems",
    "Quiz the crew on garbage management",
    "check the water level in the ballast tank",
    "enter the daily readings for each fuel tank",
    "Replace the gasket on the cooling water pump",   # "gas" inside a word must not match
]


@pytest.mark.parametrize("request_text", SAFETY_CRITICAL)
def test_safety_critical_requests(request_text):
    r = classify_request(request_text)
    assert r.tier == "safety_critical" and r.matches


@pytest.mark.parametrize("request_text", LOW)
def test_low_risk_requests(request_text):
    assert classify_request(request_text).tier == "low"


def test_every_activity_has_a_source_and_terms():
    rules = load_risk_rules()
    assert rules.status == "draft"
    for a in rules.activities:
        assert a.source.strip() and a.terms


def test_matches_name_the_activity_and_source():
    m = classify_request("enclosed space entry").matches[0]
    assert m.activity == "enclosed_space_entry" and "MSC.581(110)" in m.source


def _training_config(purpose: str, tier: str) -> AgentConfig:
    return AgentConfig(id="t", name="t", purpose=purpose, roles_allowed=["crew"], knowledge_tags=[],
                       rule_sets=[], risk_tier=tier, status="draft",
                       steps=[{"id": "q", "block": "quiz", "settings": {"title": "Quiz", "source": "from_docs", "tags": ["engine_room"]},
                               "next": None}])


def test_validate_refuses_low_tier_for_a_safety_critical_request():
    cfg = _training_config("Train crew on enclosed space entry", "low")
    errors = validate_config(cfg)
    assert any("risk_tier must be 'safety_critical'" in e and "enclosed space" in e for e in errors), errors


def test_validate_accepts_low_tier_for_a_training_request():
    cfg = _training_config("Train junior engineers on engine room inspections with quizzes", "low")
    assert validate_config(cfg) == []


def test_hand_written_ese_config_is_safety_critical():
    data = yaml.safe_load((ROOT / "configs" / "ese_entry_m1.yaml").read_text(encoding="utf-8"))
    assert classify_request(data["purpose"]).tier == "safety_critical"
