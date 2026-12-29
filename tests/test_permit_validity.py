"""Entry permit validity: never more than 8 hours (MSC.581(110) para 5.2), and expired permits fail.

Plain rule checks on the ese_permit_v1 file; no LLM. The rule_check block works out the hours
from the "permit_valid_hours" field and the approval time, and ignores typed-in derived values.
"""

from datetime import datetime, timedelta, timezone

import pytest

from blocks.library import RuleCheck
from contracts.models import RunState
from rules.check import all_passed, check_rules
from rules.registry import load_rule_sets


def state(outputs):
    return RunState(run_id="r1", agent_id="a1", user_id="1", step_id="s", outputs=outputs)


def by_id(results):
    return {r.rule_id: r.status for r in results}


def test_maximum_is_8_hours_and_cites_msc581():
    rule = next(r for r in load_rule_sets()["ese_permit_v1"].rules if r.id == "permit_validity_within_max")
    assert (rule.check, rule.value, rule.unit) == ("at_most", 8, "hours")
    assert "MSC.581(110)" in rule.source


@pytest.mark.parametrize("hours,ok", [
    (8, True), ("8.0", True), (0.5, True), (4, True),
    ("8.01", False), (9, False), (12, False), (24, False),
    (0, False),                                 # no validity period
])
def test_requested_validity(hours, ok):
    results = check_rules("ese_permit_v1", {"PERMIT_HOURS": hours, "PERMIT_HOURS_LEFT": hours})
    assert all_passed(results) is ok


@pytest.mark.parametrize("hours", [None, "abc", -2, float("nan")])
def test_missing_or_unusable_validity_fails(hours):
    readings = {} if hours is None else {"PERMIT_HOURS": hours, "PERMIT_HOURS_LEFT": hours}
    assert by_id(check_rules("ese_permit_v1", readings))["permit_validity_within_max"] == "missing"


def by_id_dump(out):
    return {r["rule_id"]: r["status"] for r in out.output["results"]}


def run_check(values, outputs=None, permit_from=None):
    settings = {"rule_set": "ese_permit_v1", "readings_from": "details"}
    if permit_from:
        settings["permit_from"] = permit_from
    return RuleCheck().run(settings, state({"details": {"values": values}, **(outputs or {})}))


def test_block_before_issue_checks_the_hours_asked_for():
    assert run_check({"permit_valid_hours": 6}).outcome == "pass"
    out = run_check({"permit_valid_hours": 10})
    assert out.outcome == "fail" and "must be at most 8 hours" in out.message


def test_block_ignores_typed_in_derived_values():
    out = run_check({"permit_valid_hours": 12, "PERMIT_HOURS": 1, "PERMIT_HOURS_LEFT": 1})
    assert out.outcome == "fail"
    out = run_check({"PERMIT_HOURS": 4, "PERMIT_HOURS_LEFT": 4})       # no real field
    assert out.outcome == "fail" and by_id_dump(out)["permit_validity_within_max"] == "missing"



def approved(hours_ago, approved=True):
    at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    return {"permit": {"approved": approved, "at": at}}


def test_block_during_entry_counts_down_from_authorisation():
    out = run_check({"permit_valid_hours": 4}, approved(1), "permit")
    assert out.outcome == "pass" and out.output["permit_valid_until"]
    out = run_check({"permit_valid_hours": 4}, approved(4.01), "permit")
    assert out.outcome == "fail" and by_id_dump(out)["permit_not_expired"] == "fail"
    out = run_check({"permit_valid_hours": 8}, approved(9), "permit")
    assert out.outcome == "fail" and "PERMIT_HOURS_LEFT" in out.message


def checked(hours_ago, go=True, rule_set="ese_permit_v1"):
    at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    return {"permit": {"go": go, "rule_set": rule_set, "checked_at": at}}


def test_without_a_sign_off_the_time_counts_from_the_check_that_passed():
    first = run_check({"permit_valid_hours": 4})
    assert run_check({"permit_valid_hours": 4}, {"permit": first.output}, "permit").outcome == "pass"
    out = run_check({"permit_valid_hours": 4}, checked(4.01), "permit")
    assert out.outcome == "fail" and by_id_dump(out)["permit_not_expired"] == "fail"


@pytest.mark.parametrize("outputs", [{}, approved(1, approved=False), {"permit": {"approved": True}},
                                     checked(1, go=False), checked(1, rule_set="ese_atmosphere_v1"),
                                     {"permit": {"go": True, "rule_set": "ese_permit_v1"}}])
def test_block_during_entry_without_an_issued_permit_fails(outputs):
    out = run_check({"permit_valid_hours": 4}, outputs, "permit")
    assert out.outcome == "fail" and by_id_dump(out)["permit_not_expired"] == "missing"
