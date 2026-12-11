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
    assert spec.inputs == ["O2", "CO2", "LFL", "H2S", "CO"]
    assert spec.status == "draft" and spec.approved_by is None


def test_every_value_cites_a_source():
    rs = load_rule_sets()["ese_atmosphere_v1"]
    for rule in rs.rules:
        if rule.check == "less_than_fraction_of_oel":
            assert "MSC.581(110)" in rule.fraction_source
            assert rule.oel.source  # TODO until the exposure-limit source is chosen
        else:
            assert "MSC.581(110) annex para 7.4" in rule.source


def test_toxic_gases_are_incomplete_until_oel_chosen():
    rs = load_rule_sets()["ese_atmosphere_v1"]
    incomplete = {r.input for r in rs.rules if not r.is_complete}
    assert incomplete == {"H2S", "CO"}


def test_draft_cannot_be_marked_approved_with_todo_values():
    data = copy.deepcopy(RAW)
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
    data["rules"][3]["oel"]["value"] = 10
    with pytest.raises(ValidationError, match="without a named source"):
        RuleSetFile.model_validate(data)


def test_unknown_fields_rejected():
    data = copy.deepcopy(RAW)
    data["rules"][0]["tolerance"] = 0.2
    with pytest.raises(ValidationError):
        RuleSetFile.model_validate(data)
