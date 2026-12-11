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
    assert validate_config(_cfg({"policy": "entry_permit_authorise", "subject": "s"})) == []
    assert any("space_type_from" in e for e in validate_config(_cfg({"policy": "entry_permit_prepare", "subject": "s"})))
    assert any("policy" in e for e in validate_config(_cfg({"policy": "nonsense", "subject": "s"})))
    assert any("approver_roles" in e for e in validate_config(_cfg({"approver_roles": ["master"], "subject": "s"})))
