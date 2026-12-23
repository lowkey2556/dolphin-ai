import jsonschema
import pytest

from blocks.registry import get_block, list_blocks
from contracts.models import BlockSpec

EXPECTED = {"ask_inputs", "search_docs", "rule_check", "checklist", "quiz", "approval", "escalate", "recover",
            "template"}


def test_all_nine_blocks_present():
    specs = list_blocks()
    assert {s.type for s in specs} == EXPECTED
    assert len(specs) == 9
    assert all(isinstance(s, BlockSpec) for s in specs)


@pytest.mark.parametrize("spec", list_blocks(), ids=lambda s: s.type)
def test_settings_schema_is_valid_json_schema(spec):
    jsonschema.Draft202012Validator.check_schema(spec.settings_schema)
    assert spec.settings_schema.get("additionalProperties") is False
    assert len(spec.description) > 40


def validate(block, settings):
    jsonschema.validate(settings, get_block(block).settings_schema,
                        cls=jsonschema.Draft202012Validator)


def test_rule_check_rejects_threshold_numbers():
    validate("rule_check", {"rule_set": "ese_atmosphere_v1", "readings_from": "gas_readings"})
    with pytest.raises(jsonschema.ValidationError):
        validate("rule_check", {"rule_set": "ese_atmosphere_v1", "readings_from": "gas_readings",
                                "min_oxygen": 18})


def test_quiz_needs_questions_or_tags():
    validate("quiz", {"title": "ER", "source": "from_docs", "tags": ["engine_room"]})
    with pytest.raises(jsonschema.ValidationError):
        validate("quiz", {"title": "ER", "source": "from_docs"})
    with pytest.raises(jsonschema.ValidationError):
        validate("quiz", {"title": "ER", "source": "fixed"})


def test_template_only_known_ids():
    validate("template", {"template_id": "ese_entry_permit"})
    with pytest.raises(jsonschema.ValidationError):
        validate("template", {"template_id": "made_up"})


def test_safety_critical_blocks():
    flagged = {s.type for s in list_blocks() if s.safety_critical}
    assert flagged == {"rule_check", "approval", "escalate", "recover"}


def test_unknown_block():
    with pytest.raises(KeyError):
        get_block("send_email")
