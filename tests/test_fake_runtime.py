"""The hand-written ESE config end to end on the real blocks, via the fake runtime."""

from datetime import date, datetime, timedelta, timezone
import shutil
from pathlib import Path

import pytest
import yaml

from blocks.library import Recover, RuleCheck, SearchDocs, default_blocks
from blocks.validate import validate_config
from contracts.models import AgentConfig, Citation, SearchResult
from fakeruntime.runner import MAX_PASSES_PER_STEP, FakeRuntime
from tests.signoff import ese_with_sign_off

ROOT = Path(__file__).parents[1]
CONFIG = AgentConfig.model_validate(yaml.safe_load((ROOT / "configs" / "ese_entry_m1.yaml").read_text(encoding="utf-8")))
GOOD = {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0, "detector_id": "GAS-001",
        "calibration_valid_until": (date.today() + timedelta(days=60)).isoformat()}
OFFICER = {"user_id": "2", "username": "dev_master", "roles": ["master", "officer"]}
CHIEF_OFFICER = {"user_id": "3", "username": "dev_chief_officer", "roles": ["chief_officer", "officer"]}
CHIEF_ENGINEER = {"user_id": "4", "username": "dev_chief_engineer", "roles": ["chief_engineer", "officer"]}
ALL_PRECONDITIONS = ["risk_assessed", "isolated", "ventilated", "vent_stopped", "rescue_ready", "comms"]


def fake_search(query, tags, k):
    return [SearchResult(text="3 Before testing: 3.2 Stop ventilation ...", score=0.9,
                         citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="Stop ventilation"))]


def fake_procedure(query, tags):
    return [SearchResult(text="Ventilate further, wait, then retest.", score=0.9,
                         citation=Citation(doc_id="SMS-ESE-03", section="6.1", page=2, quote="Ventilate further"))]


@pytest.fixture
def fixture_rules(tmp_path):
    """Rule set copy with TEST-ONLY OELs, so the GO path can be exercised."""
    data = yaml.safe_load((ROOT / "rules" / "ese_atmosphere_v1.yaml").read_text(encoding="utf-8"))
    for r in data["rules"]:
        if r["input"] in ("H2S", "CO"):
            r["oel"] = {"value": 10, "basis": "TEST", "source": "TEST FIXTURE ONLY"}
    (tmp_path / "ese_atmosphere_v1.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    shutil.copy(ROOT / "rules" / "ese_permit_v1.yaml", tmp_path)
    return tmp_path


def runtime(rules_dir=None):
    audit = []
    blocks = default_blocks(search_docs=SearchDocs(search_fn=fake_search),
                            **({"rule_check": RuleCheck(rules_dir=rules_dir)} if rules_dir else {}))
    blocks["recover"] = Recover(procedure_fn=fake_procedure)
    return FakeRuntime(blocks=blocks, audit=audit.append), audit


def test_config_is_valid():
    assert validate_config(CONFIG) == []


def test_full_entry_with_gas_retest_loop_and_escalation(fixture_rules):
    rt, audit = runtime(fixture_rules)
    run = rt.start(CONFIG, user_id="1", user_roles=["officer"])
    assert run.status == "waiting_input" and run.current == "space_details"
    rt.send(run.run_id, {"values": {"space_name": "No. 2 DB tank", "reason": "Inspection",
                                    "entrants": "A, B", "attendant": "C", "space_type": "deck",
                                    "permit_valid_hours": 4}})
    rt.send(run.run_id, {"ticked": ALL_PRECONDITIONS})
    assert run.outputs["how_to_test"]["results"][0]["citation"]["section"] == "3.2"
    assert run.current == "gas_readings"

    rt.send(run.run_id, {"values": {**GOOD, "O2": 19.5}})            # bad reading -> NO-GO
    assert run.current == "gas_alert" and run.status == "waiting_event"          # an officer is alerted at once
    assert run.history[-2]["outcome"] == "fail" and "NO-GO" in run.history[-2]["message"]
    rt.send(run.run_id, {"ack": True, "by": OFFICER})
    assert run.current == "fix_atmosphere" and run.status == "waiting_input"
    rt.send(run.run_id, {"choice": "refer", "comment": "fan is broken"})
    assert run.outputs["fix_atmosphere"]["comment"] == "fan is broken"
    assert run.current == "escalate_officer" and run.status == "waiting_event"
    rt.send(run.run_id, {"timeout": True, "by": None})               # officer slow: re-escalate
    assert run.current == "escalate_officer" and run.status == "waiting_event"
    rt.send(run.run_id, {"ack": True, "by": OFFICER})                # acknowledged -> every check again
    assert run.current == "preconditions"
    rt.send(run.run_id, {"ticked": ALL_PRECONDITIONS})
    assert run.current == "gas_readings"

    rt.send(run.run_id, {"values": GOOD})                            # GO
    assert "Enclosed space entry permit record" in run.outputs["permit_record"]["document"]
    assert run.current == "work_status"

    assert run.outputs["permit_validity"]["go"] is True

    rt.send(run.run_id, {"ticked": []})                              # still working, permit in date -> retest timer
    assert run.outputs["permit_in_date"]["go"] is True
    assert run.current == "retest_due" and run.prompt["for_event"] == "timer"
    rt.send(run.run_id, {"timeout": True})
    assert run.current == "retest_readings"
    rt.send(run.run_id, {"values": GOOD})
    assert run.current == "work_status"
    rt.send(run.run_id, {"ticked": ["finished"]})
    assert run.status == "finished"
    assert run.outputs["close_record"]["document"].startswith("# Gas test record")

    steps = [h["step"] for h in run.history]
    assert steps.count("gas_readings") == 2 and steps.count("escalate_officer") == 2
    assert audit[0].step == "run_started" and audit[-1].step == "run_finished"
    assert len(audit) == len(run.history) + 2 + 4                    # + start/finish + 4 wait resumes
    assert all(e.run_id == run.run_id and e.agent_id == "ese_entry_m1" for e in audit)


def test_real_rule_set_uses_eh40_limits():
    rt, _ = runtime()
    run = rt.start(CONFIG, user_id="1", user_roles=["officer"])
    rt.send(run.run_id, {"values": {"space_name": "x", "reason": "y", "entrants": "a", "attendant": "b",
                                    "space_type": "engine", "permit_valid_hours": 4}})
    rt.send(run.run_id, {"ticked": ALL_PRECONDITIONS})
    rt.send(run.run_id, {"values": {**GOOD, "CO": 10}})          # CO entry limit is below 10 ppm
    assert run.current == "gas_alert"
    assert "must be below 10 ppm" in run.outputs["atmosphere_check"]["results"][4]["message"]


def test_failed_precondition_offers_steps_or_an_officer():
    rt, _ = runtime()
    run = rt.start(CONFIG, user_id="1", user_roles=["crew"])
    rt.send(run.run_id, {"values": {"space_name": "x", "reason": "y", "entrants": "a", "attendant": "b",
                                    "space_type": "engine", "permit_valid_hours": 4}})
    rt.send(run.run_id, {"ticked": ["risk_assessed"]})
    assert run.current == "fix_preconditions"
    rt.send(run.run_id, {"choice": "steps"})
    assert run.current == "preconditions"                        # the checklist is done again
    rt.send(run.run_id, {"ticked": ["risk_assessed"]})
    rt.send(run.run_id, {"choice": "refer"})
    assert run.current == "escalate_officer"


def test_recovery_steps_never_turn_a_no_go_into_a_permit(fixture_rules):
    rt, _ = runtime(fixture_rules)
    run = rt.start(CONFIG, user_id="1", user_roles=["crew"])
    _to_entry(rt, run, 4, {**GOOD, "O2": 19.5})
    rt.send(run.run_id, {"ack": True, "by": OFFICER})
    assert run.current == "fix_atmosphere" and run.prompt["steps"][0]["citation"]["section"] == "6.1"
    rt.send(run.run_id, {"decision": "approve", "ticked": ["x"]})    # anything but a choice changes nothing
    assert run.current == "fix_atmosphere"
    rt.send(run.run_id, {"choice": "steps"})
    assert run.current == "gas_readings" and run.outputs["atmosphere_check"]["go"] is False
    rt.send(run.run_id, {"values": {**GOOD, "O2": 19.5}})
    assert run.current == "gas_alert"                                # still NO-GO, and the officer is told again
    rt.send(run.run_id, {"ack": True, "by": OFFICER})
    rt.send(run.run_id, {"choice": "steps"})
    rt.send(run.run_id, {"values": GOOD})
    assert run.current == "work_status"
    assert [h["step"] for h in run.history].count("gas_alert") == 2  # one alert for each failed test


def test_optional_sign_off_needs_the_right_officer(fixture_rules):
    rt, _ = runtime(fixture_rules)
    assert validate_config(ese_with_sign_off()) == []
    run = rt.start(ese_with_sign_off(), user_id="1", user_roles=["officer"])
    _to_entry(rt, run, 4)
    assert run.current == "permit_approval" and run.status == "waiting_input"
    rt.send(run.run_id, {"decision": "approve", "by": {"user_id": "1", "username": "me", "roles": ["chief_officer"]}})
    assert run.current == "permit_approval"                          # can't approve own request
    rt.send(run.run_id, {"decision": "approve", "by": CHIEF_ENGINEER})
    assert run.current == "permit_approval"                          # deck space: chief officer or master
    rt.send(run.run_id, {"decision": "approve", "by": CHIEF_OFFICER})
    assert run.current == "work_status"


def test_rejected_permit_can_be_corrected_or_referred(fixture_rules):
    rt, _ = runtime(fixture_rules)
    run = rt.start(ese_with_sign_off(), user_id="1", user_roles=["crew"])
    _to_entry(rt, run, 4)
    rt.send(run.run_id, {"decision": "reject", "by": CHIEF_OFFICER})
    assert run.current == "fix_permit"
    rt.send(run.run_id, {"choice": "refer"})
    assert run.current == "escalate_permit"
    rt.send(run.run_id, {"ack": True, "by": CHIEF_OFFICER})
    assert run.current == "space_details"

def test_loop_cap_stops_endless_reescalation():
    rt, _ = runtime()
    run = rt.start(CONFIG, user_id="1", user_roles=["crew"])
    rt.send(run.run_id, {"values": {"space_name": "x", "reason": "y", "entrants": "a", "attendant": "b",
                                    "space_type": "engine", "permit_valid_hours": 4}})
    rt.send(run.run_id, {"ticked": []})
    rt.send(run.run_id, {"choice": "refer"})
    for _ in range(MAX_PASSES_PER_STEP):
        rt.send(run.run_id, {"timeout": True})
    assert run.status == "stopped" and "Loop cap" in run.message
    assert run.message.startswith("NO-GO") and run.last_outcome == "fail"


def test_sending_to_finished_run_is_refused(fixture_rules):
    rt, _ = runtime(fixture_rules)
    cfg = CONFIG.model_copy(update={"steps": [CONFIG.steps[-1].model_copy(update={"next": None})]})
    run = rt.start(cfg, user_id="1", user_roles=["crew"])
    assert run.status == "finished"
    with pytest.raises(ValueError):
        rt.send(run.run_id, {"ack": True})


def _to_entry(rt, run, hours, readings=GOOD):
    rt.send(run.run_id, {"values": {"space_name": "x", "reason": "y", "entrants": "a", "attendant": "b",
                                    "space_type": "deck", "permit_valid_hours": hours}})
    rt.send(run.run_id, {"ticked": ALL_PRECONDITIONS})
    rt.send(run.run_id, {"values": readings})


def test_permit_longer_than_8_hours_is_never_issued(fixture_rules):
    rt, _ = runtime(fixture_rules)
    run = rt.start(CONFIG, user_id="1", user_roles=["officer"])
    _to_entry(rt, run, 12)
    assert run.current == "fix_permit"
    assert "must be at most 8 hours" in run.outputs["permit_validity"]["results"][1]["message"]
    assert "permit_record" not in run.outputs


def test_expired_permit_orders_everyone_out(fixture_rules):
    rt, _ = runtime(fixture_rules)
    run = rt.start(CONFIG, user_id="1", user_roles=["officer"])
    _to_entry(rt, run, 2)
    assert run.current == "work_status"
    # the permit was issued 3 hours ago; a 2-hour permit has expired
    run.outputs["permit_validity"]["checked_at"] = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    rt.send(run.run_id, {"ticked": []})
    assert run.current == "permit_expired" and run.outputs["permit_in_date"]["go"] is False
    rt.send(run.run_id, {"ack": True, "by": OFFICER})
    assert run.status == "finished"
