import copy

import pytest
import yaml
from pydantic import ValidationError

from rules.registry import RULES_DIR, list_rule_sets, load_rule_sets
from rules.schema import RuleSetFile

RAW = yaml.safe_load((RULES_DIR / "ese_atmosphere_v1.yaml").read_text(encoding="utf-8"))


def test_ese_atmosphere_loads_and_lists():
    specs = {s.id: s for s in list_rule_sets()}
    spec = specs["ese_atmosphere_v1"]
    assert spec.inputs == ["O2", "CO2", "LFL", "H2S", "CO", "CAL_DAYS_LEFT"]
    assert spec.status == "draft" and spec.approved_by is None


def test_every_value_cites_a_source():
    rs = load_rule_sets()["ese_atmosphere_v1"]
    for rule in rs.rules:
        if rule.check == "less_than_fraction_of_oel":
            assert "MSC.581(110)" in rule.fraction_source
            assert "EH40/2005" in rule.oel.source and rule.oel.basis == "8-hour TWA"
        else:
            assert "MSC.581(110) annex para 7." in rule.source   # 7.4 limits; 7.2 calibration


def test_every_rule_is_complete():
    rs = load_rule_sets()["ese_atmosphere_v1"]
    assert all(r.is_complete for r in rs.rules)
    oel = {r.input: r.oel.value for r in rs.rules if r.oel}
    assert oel == {"H2S": 5, "CO": 20}      # EH40 2020, 8-hour TWA


def test_draft_cannot_be_marked_approved_with_todo_values():
    data = copy.deepcopy(RAW)
    data["rules"][3]["oel"] = {"value": None, "basis": None, "source": "TODO"}
    data["status"] = "approved"
    data["approved_by"] = "master"
    with pytest.raises(ValidationError, match="TODO values"):
        RuleSetFile.model_validate(data)


def test_value_without_source_is_rejected():
    data = copy.deepcopy(RAW)
    data["rules"][1]["source"] = ""
    with pytest.raises(ValidationError, match="needs value and source"):
        RuleSetFile.model_validate(data)


def test_oel_value_without_named_source_is_rejected():
    data = copy.deepcopy(RAW)
    data["rules"][3]["oel"]["source"] = "TODO"
    with pytest.raises(ValidationError, match="without a named source"):
        RuleSetFile.model_validate(data)


def test_unknown_fields_rejected():
    data = copy.deepcopy(RAW)
    data["rules"][0]["tolerance"] = 0.2
    with pytest.raises(ValidationError):
        RuleSetFile.model_validate(data)
