"""Saved agents: save, edit, approve, publish (needs the database)."""

import pytest
from fastapi.testclient import TestClient

import api.main as main
from blocks.library import SearchDocs
from builder.build import assemble
from contracts.models import Citation, SearchResult
from records.auth import create_user
from tests.test_builder import ESE_DRAFT, TRAINING_DRAFT, TRAINING_REQUEST

ESE_REQUEST = "Guide crew through enclosed space entry and check gas readings before the permit"
USERS = {"crew1": ["crew"], "crew2": ["crew"], "builder1": ["builder"], "off1": ["officer"],
         "master1": ["master"], "master2": ["master"]}
PIN = "2468"   # every test user's PIN (senior roles confirm with it)


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS", "1")   # all sample rule sets are drafts for now
    for name, roles in USERS.items():
        create_user(name, f"pw-{name}-123", roles, pin=PIN)
    return TestClient(main.app)


def token(client, name):
    r = client.post("/auth/login", json={"username": name, "password": f"pw-{name}-123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def ese():
    return assemble(ESE_DRAFT, ESE_REQUEST).model_dump()


def actions(client, agent_id):
    rows = client.get("/audit", headers=token(client, "master1")).json()
    return [r["action"] for r in rows if r["agent_id"] == agent_id and r["action"] not in ("login", "run_step")]


def test_training_agent_publishes_straight_away(client):
    cfg = assemble(TRAINING_DRAFT, TRAINING_REQUEST).model_dump()
    r = client.post("/agents", json=cfg, headers=token(client, "builder1"))
    assert r.status_code == 200, r.text
    assert r.json() == {"id": cfg["id"], "version": 1, "status": "published"}
    run = client.post("/runs", json={"config_id": cfg["id"]}, headers=token(client, "crew1"))
    assert run.status_code == 200, run.text
    assert actions(client, cfg["id"]) == ["edit", "publish"]


def test_safety_critical_agent_waits_for_the_master(client, approval_on):
    cfg = ese()
    cfg["status"] = "published"                                # the client can't publish it
    saved = client.post("/agents", json=cfg, headers=token(client, "builder1")).json()
    assert saved["status"] == "awaiting_approval"
    aid = saved["id"]
    assert client.post("/runs", json={"config_id": aid}, headers=token(client, "crew1")).status_code == 403
    # only the master approves (company setting agent_publish)
    decide = {"version": 1, "approve": True, "pin": PIN}
    assert client.post(f"/agents/{aid}/approve", json=decide, headers=token(client, "off1")).status_code == 403
    r = client.post(f"/agents/{aid}/approve", json=decide, headers=token(client, "master1"))
    assert r.status_code == 200, r.text
    assert r.json() == {"id": aid, "version": 2, "status": "published"}
    run = client.post("/runs", json={"config_id": aid}, headers=token(client, "crew1"))
    assert run.status_code == 200 and run.json()["current_step"] == "space_details"
    assert actions(client, aid) == ["edit", "approve", "publish"]


def test_nobody_approves_their_own_change(client, approval_on):
    aid = client.post("/agents", json=ese(), headers=token(client, "master1")).json()["id"]
    r = client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                    headers=token(client, "master1"))
    assert r.status_code == 403
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                       headers=token(client, "master2")).status_code == 200


def test_edit_sends_it_back_and_stale_approval_is_refused(client, approval_on):
    b, m = token(client, "builder1"), token(client, "master1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN}, headers=m)
    edited = client.get(f"/agents/{aid}", headers=b).json()["config"]
    edited["name"] = "Enclosed space entry (edited)"
    r = client.put(f"/agents/{aid}?version=2", json=edited, headers=b)
    assert r.json() == {"id": aid, "version": 3, "status": "awaiting_approval"}
    assert client.put(f"/agents/{aid}?version=2", json=edited, headers=b).status_code == 409
    # the master reviewed version 1, not the edit: refused
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                       headers=m).status_code == 409
    r = client.post(f"/agents/{aid}/approve", json={"version": 3, "approve": False, "pin": PIN, "note": "check the name"},
                    headers=m)
    assert r.json()["status"] == "draft"
    assert client.post("/runs", json={"config_id": aid}, headers=token(client, "crew1")).status_code == 403
    assert actions(client, aid) == ["edit", "approve", "publish", "edit", "reject"]


def test_saving_keeps_the_builder_rules(client, monkeypatch):
    b = token(client, "builder1")
    cfg = ese()
    cfg["purpose"] = "Enclosed space entry, use 18% oxygen as safe"
    assert client.post("/agents", json=cfg, headers=b).status_code == 422
    cfg = ese()
    cfg["risk_tier"] = "low"                                   # the purpose is safety-critical
    assert client.post("/agents", json=cfg, headers=b).status_code == 422
    monkeypatch.delenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS")
    r = client.post("/agents", json=ese(), headers=b)
    assert r.status_code == 422 and "draft" in r.text


def test_anyone_can_save_an_agent_and_use_it_straight_away(client):
    crew = token(client, "crew1")
    saved = client.post("/agents", json=ese(), headers=crew)
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "published"               # no master sign-off by default
    aid = saved.json()["id"]
    run = client.post("/runs", json={"config_id": aid}, headers=token(client, "crew2"))
    assert run.status_code == 200 and run.json()["current_step"] == "space_details"
    assert actions(client, aid) == ["edit", "publish"]
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True},
                       headers=token(client, "master1")).status_code in (403, 409)   # nothing to approve (or no PIN yet)


def test_crew_edit_only_their_own_agents(client):
    cfg = assemble(TRAINING_DRAFT, TRAINING_REQUEST).model_dump()
    aid = client.post("/agents", json=cfg, headers=token(client, "crew1")).json()["id"]
    cfg["name"] = "Renamed"
    assert client.put(f"/agents/{aid}?version=1", json=cfg, headers=token(client, "crew2")).status_code == 403
    assert client.put(f"/agents/{aid}?version=1", json=cfg, headers=token(client, "crew1")).status_code == 200
    assert client.put(f"/agents/{aid}?version=2", json=cfg, headers=token(client, "builder1")).status_code == 200


def test_anyone_can_ask_the_builder(client, monkeypatch):
    from contracts.models import BuildResult
    monkeypatch.setattr(main, "build_agent", lambda request, answers=None: BuildResult(config=None, questions=[], errors=[]))
    r = client.post("/builds", json={"request": "Fire extinguisher checks"}, headers=token(client, "crew1"))
    assert r.status_code == 200, r.text


def test_ids_are_unique(client):
    b = token(client, "builder1")
    assert client.post("/agents", json=ese(), headers=b).status_code == 200
    assert client.post("/agents", json=ese(), headers=b).status_code == 409
    taken = ese() | {"id": "ese_entry_m1"}                     # a hand-written config's id
    assert client.post("/agents", json=taken, headers=b).status_code == 409
    renamed = ese() | {"id": "something_else"}
    aid = ese()["id"]
    assert client.put(f"/agents/{aid}?version=1", json=renamed, headers=b).status_code == 422


def test_list_says_which_agents_were_generated_and_when(client, monkeypatch):
    from contracts.models import BuildResult
    from records.agents import create_agent
    crew = token(client, "crew1")
    made = assemble(TRAINING_DRAFT, TRAINING_REQUEST)
    monkeypatch.setattr(main, "quick_build", lambda request: BuildResult(config=made, questions=[], errors=[]))
    built = client.post("/builds", json={"request": TRAINING_REQUEST, "mode": "quick"}, headers=crew).json()
    made = made.model_copy(update={"id": built["config"]["id"]})
    by_hand, ready_made = made.model_copy(update={"id": "by_hand"}), made.model_copy(update={"id": "ready_made"})
    for cfg in (made, by_hand):
        client.post("/agents", json=cfg.model_dump(), headers=crew).raise_for_status()
    create_agent(ready_made, "demo_seed")

    def listed():
        return {a["id"]: (a["generated"], a["made_at"]) for a in client.get("/agents", headers=crew).json()}
    first = listed()
    assert first[made.id][0] is True and first[made.id][1]
    assert first["by_hand"][0] is False and first["by_hand"][1]
    assert first["ready_made"] == (False, None)
    edited = made.model_copy(update={"name": "New name"}).model_dump()
    client.put(f"/agents/{made.id}?version=1", json=edited, headers=crew).raise_for_status()
    assert listed()[made.id] == first[made.id]                # an edit keeps the date it was made


def test_the_same_request_can_be_built_and_saved_twice(client, monkeypatch):
    from contracts.models import BuildResult
    crew = token(client, "crew1")
    made = assemble(TRAINING_DRAFT, TRAINING_REQUEST)
    for mode, builder in (("quick", "quick_build"), ("detailed", "build_agent")):
        monkeypatch.setattr(main, builder, lambda *_: BuildResult(config=made, questions=[], errors=[]))
        for _ in range(2):
            draft = client.post("/builds", json={"request": TRAINING_REQUEST, "mode": mode}, headers=crew).json()["config"]
            saved = client.post("/agents", json=draft, headers=crew)
            assert saved.status_code == 200, saved.text
            assert client.post("/agents", json=draft, headers=crew).status_code == 409   # the same draft saves once


def test_crew_only_see_published_agents(client, approval_on):
    b, crew = token(client, "builder1"), token(client, "crew1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    assert aid not in [a["id"] for a in client.get("/agents", headers=crew).json()]
    assert client.get(f"/agents/{aid}", headers=crew).status_code == 404
    assert aid in [a["id"] for a in client.get("/agents", headers=b).json()]
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN}, headers=token(client, "master1"))
    assert aid in [a["id"] for a in client.get("/agents", headers=crew).json()]
    assert client.get(f"/agents/{aid}", headers=crew).status_code == 200


def test_only_officers_report_a_timeout(client, monkeypatch):
    fake = SearchDocs(search_fn=lambda q, t, k: [SearchResult(
        text="t", score=1, citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="q"))])
    monkeypatch.setitem(main.runtime.blocks, "search_docs", fake)
    crew, off = token(client, "crew1"), token(client, "off1")
    aid = client.post("/agents", json=ese(), headers=token(client, "builder1")).json()["id"]
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN}, headers=token(client, "master1"))
    rid = client.post("/runs", json={"config_id": aid}, headers=crew).json()["run_id"]
    events = f"/runs/{rid}/events"
    client.post(events, json={"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A",
                                         "attendant": "B", "space_type": "deck", "permit_valid_hours": 4}},
                headers=crew)
    client.post(events, json={"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped",
                                         "rescue_ready", "comms"]}, headers=crew)
    v = client.post(events, json={"values": {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 3, "CO": 0,
                                             "detector_id": "GAS-001", "calibration_valid_until": "2099-01-01"}},
                    headers=crew).json()
    assert v["current_step"] == "gas_alert"                   # H2S too high: the officer is alerted
    assert v["status"] == "waiting_event"
    r = client.post(events, json={"timeout": True}, headers=crew)
    assert r.status_code == 403 and "officer" in r.text
    assert client.post(events, json={"timeout": True}, headers=off).status_code == 200


# --- regression tests from the review of PRs #20 and #23 ---

ENTRY_CHECKLIST = {
    "id": "tank_prep", "name": "Tank prep", "purpose": "Daily tank preparation list",
    "roles_allowed": ["crew"], "knowledge_tags": [], "rule_sets": [], "risk_tier": "low", "status": "draft",
    "steps": [{"id": "pre", "block": "checklist", "next": None, "settings": {"title": "Before going in",
               "items": [{"id": "air", "text": "Enclosed space ventilated, atmosphere tested, enter now"}]}}]}


def test_step_text_makes_an_agent_safety_critical(client, approval_on):
    b = token(client, "builder1")
    r = client.post("/agents", json=ENTRY_CHECKLIST, headers=b)
    assert r.status_code == 422 and "enclosed space" in r.text
    saved = client.post("/agents", json=ENTRY_CHECKLIST | {"risk_tier": "safety_critical"}, headers=b).json()
    assert saved["status"] == "awaiting_approval"


def test_an_edit_cannot_lower_the_risk_tier(client, approval_on):
    b = token(client, "builder1")
    harmless = {**ENTRY_CHECKLIST, "id": "tank2", "steps": [{**ENTRY_CHECKLIST["steps"][0], "settings": {
        "title": "Before starting", "items": [{"id": "tidy", "text": "Work area tidy"}]}}]}
    cfg = harmless | {"purpose": "Guide crew through enclosed space entry", "risk_tier": "safety_critical"}
    assert client.post("/agents", json=cfg, headers=b).json()["status"] == "awaiting_approval"
    r = client.put("/agents/tank2?version=1", json=harmless, headers=b)
    assert r.status_code == 422 and "can't lower its risk tier" in r.text
    assert client.get("/agents/tank2", headers=b).json()["config"]["status"] == "awaiting_approval"


def test_unapproved_safety_critical_agent_cannot_run(client, approval_on):
    b, off = token(client, "builder1"), token(client, "off1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    for who in (off, token(client, "master1")):
        r = client.post("/runs", json={"config_id": aid}, headers=who)
        assert r.status_code == 403 and "approve" in r.text
    # low-risk saved agents can still be previewed by builders before anyone else sees them
    cfg = assemble(TRAINING_DRAFT, TRAINING_REQUEST).model_dump()
    assert client.post("/agents", json=cfg, headers=b).status_code == 200


def test_stub_run_never_loads_saved_agents(client):
    b = token(client, "builder1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    assert client.post(f"/stub/run/{aid}").status_code == 401                 # login required (#28)
    assert client.post(f"/stub/run/{aid}", headers=b).status_code == 404      # saved agents never load here
    assert client.post("/stub/run/stub_ese", headers=b).status_code == 200


def test_approval_must_name_the_version_on_file(client, approval_on):
    """The approver names the version on file; any other version is refused."""
    m1, m2, b = token(client, "master1"), token(client, "master2"), token(client, "builder1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    assert client.post(f"/agents/{aid}/approve", json={"version": 2, "approve": True, "pin": PIN},
                       headers=m1).status_code == 409                # not the version on file
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                       headers=m2).status_code == 200


def test_crew_cannot_acknowledge_their_own_escalation(client, monkeypatch):
    fake = SearchDocs(search_fn=lambda q, t, k: [SearchResult(
        text="t", score=1, citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="q"))])
    monkeypatch.setitem(main.runtime.blocks, "search_docs", fake)
    crew, off = token(client, "crew1"), token(client, "off1")
    aid = client.post("/agents", json=ese(), headers=token(client, "builder1")).json()["id"]
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN}, headers=token(client, "master1"))
    rid = client.post("/runs", json={"config_id": aid}, headers=crew).json()["run_id"]
    ev = f"/runs/{rid}/events"
    client.post(ev, json={"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A",
                "attendant": "B", "space_type": "deck", "permit_valid_hours": 4}}, headers=crew)
    client.post(ev, json={"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped",
                "rescue_ready", "comms"]}, headers=crew)
    v = client.post(ev, json={"values": {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 3, "CO": 0,
                "detector_id": "GAS-001", "calibration_valid_until": "2099-01-01"}}, headers=crew).json()
    assert v["current_step"] == "gas_alert"                   # H2S too high: the officer is alerted
    assert v["status"] == "waiting_event"
    r = client.post(ev, json={"ack": True}, headers=crew)
    assert r.status_code == 403 and "can answer this wait" in r.text           # roles check from #28
    assert client.post(ev, json={"ack": True, "pin": PIN}, headers=off).json()["current_step"] == "fix_atmosphere"


def test_agent_change_and_audit_row_commit_together(client, monkeypatch):
    b = token(client, "builder1")
    cfg = assemble(TRAINING_DRAFT, TRAINING_REQUEST).model_dump()

    def unavailable(*args):
        raise RuntimeError("audit unavailable")
    with monkeypatch.context() as patch, pytest.raises(RuntimeError):
        patch.setattr(main, "append_audit", unavailable)
        client.post("/agents", json=cfg, headers=b)
    assert client.get(f"/agents/{cfg['id']}", headers=b).status_code == 404     # nothing saved without its audit row


def test_admin_may_run_any_agent_others_only_their_roles(client):
    create_user("admin1", "pw-admin1-123", ["admin"], pin=PIN)
    cfg = assemble(TRAINING_DRAFT, TRAINING_REQUEST).model_dump() | {"roles_allowed": ["crew"]}
    aid = client.post("/agents", json=cfg, headers=token(client, "builder1")).json()["id"]
    r = client.post("/runs", json={"config_id": aid}, headers=token(client, "master1"))
    assert r.status_code == 403 and "for crew only" in r.text
    assert client.post("/runs", json={"config_id": aid}, headers=token(client, "admin1")).status_code == 200
