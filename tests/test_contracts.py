"""Checks the contracts themselves enforce (docs/contracts-notes.md)."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from contracts import AuditEvent, RuleCheckResult, Step


def test_audit_event_needs_timezone_aware_time():
    base = dict(action="build", user_id="1", agent_id="a", step="s", payload={})
    assert AuditEvent(**base, at=datetime.now(timezone.utc)).run_id is None
    with pytest.raises(ValidationError):
        AuditEvent(**base, at=datetime.now())


def test_audit_event_action_is_a_known_kind():
    with pytest.raises(ValidationError):
        AuditEvent(action="whatever", user_id="1", agent_id="a", step="s", payload={},
                   at=datetime.now(timezone.utc))


@pytest.mark.parametrize("status,passed", [("fail", True), ("missing", True), ("pass", False)])
def test_rule_check_passed_must_match_status(status, passed):
    with pytest.raises(ValidationError):
        RuleCheckResult(rule_id="r", status=status, passed=passed, message="", threshold_source="s")


def test_step_next_only_takes_pass_and_fail_keys():
    assert Step(id="a", block="checklist", settings={}, next={"pass": "b", "fail": "c"})
    with pytest.raises(ValidationError):
        Step(id="a", block="checklist", settings={}, next={"ok": "b"})
