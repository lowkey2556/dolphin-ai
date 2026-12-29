"""Company role settings: who approves what comes from rules/policy/roles.yaml."""

import pytest
from pydantic import ValidationError

from blocks.validate import validate_config
from contracts.models import AgentConfig
from rules.roles import NoApprovers, RoleSettings, approvers_for, load_role_settings


def test_team_decision_defaults():
    assert approvers_for("entry_permit_prepare", "deck") == ["chief_officer"]
    assert approvers_for("entry_permit_prepare", "engine") == ["chief_engineer"]
    assert approvers_for("entry_permit_authorise") == ["master"]
    assert approvers_for("entry_permit_sign_off", "deck") == ["chief_officer", "master"]    # one of them is enough
    assert approvers_for("entry_permit_sign_off", "engine") == ["chief_engineer", "master"]
    assert approvers_for("agent_publish") == ["master"]


def test_space_dependent_policy_needs_a_known_space_type():
    for space in (None, "galley"):
        with pytest.raises(NoApprovers):
            approvers_for("entry_permit_prepare", space)
    with pytest.raises(KeyError):
        approvers_for("no_such_policy")


def test_a_company_can_change_approvers():
    data = load_role_settings().model_dump()
    data["approvals"]["entry_permit_authorise"] = {"description": "x", "roles": ["chief_officer"]}
    assert approvers_for("entry_permit_authorise", settings=RoleSettings.model_validate(data)) == ["chief_officer"]


@pytest.mark.parametrize("policy", [
    {"description": "x", "roles": ["captain"]},                        # not a listed role
    {"description": "x"},                                              # no roles at all
    {"description": "x", "roles": []},
    {"description": "x", "roles": ["master"], "by_space_type": {"deck": ["master"]}},
])
def test_bad_settings_are_refused(policy):
    data = load_role_settings().model_dump()
    data["approvals"]["bad"] = policy
    with pytest.raises(ValidationError):
        RoleSettings.model_validate(data)


def _cfg(approval_settings: dict) -> AgentConfig:
    return AgentConfig(id="t", name="t", purpose="Approve something", roles_allowed=["crew"],
                       knowledge_tags=[], rule_sets=[], risk_tier="safety_critical", status="draft",
                       steps=[{"id": "details", "block": "ask_inputs", "next": "ok",
                               "settings": {"fields": [{"name": "space_type", "label": "Space", "type": "text"}]}},
                              {"id": "ok", "block": "approval", "next": None, "wait": {"for_event": "approval"},
                               "settings": approval_settings}])


def test_validate_config_checks_approval_settings():
    assert validate_config(_cfg({"policy": "agent_publish", "subject": "s"})) == []
    assert any("space_type_from" in e for e in validate_config(_cfg({"policy": "entry_permit_prepare", "subject": "s"})))
    assert any("policy" in e for e in validate_config(_cfg({"policy": "nonsense", "subject": "s"})))
    assert any("approver_roles" in e for e in validate_config(_cfg({"approver_roles": ["master"], "subject": "s"})))


def test_entry_permit_must_check_its_validity_before_issue_and_during_entry():
    errors = validate_config(_cfg({"policy": "entry_permit_authorise", "subject": "s"}))
    assert any("before the permit is issued" in e for e in errors)
    assert any("permit_from 'ok' during the work" in e for e in errors)


def test_validity_rule_sets_named_by_policies_exist():
    from rules.registry import load_rule_sets
    named = {p.validity_rule_set for p in load_role_settings().approvals.values()} - {None}
    assert named == {"ese_permit_v1"} and named <= set(load_rule_sets())


def test_permit_from_must_name_the_step_that_issued_the_permit():
    from tests.signoff import ese_with_sign_off
    config = ese_with_sign_off()
    step = next(s for s in config.steps if s.id == "permit_in_date")
    for wrong in ("atmosphere_check", "permit_in_date"):             # another rule set, or itself
        step.settings["permit_from"] = wrong
        assert any(f"'{wrong}' is not an approval step" in e for e in validate_config(config))
    step.settings["permit_from"] = "space_details"
    errors = validate_config(config)
    assert any("'space_details' is not an approval step" in e for e in errors)
    assert any("permit_from 'permit_approval' during the work" in e for e in errors)
