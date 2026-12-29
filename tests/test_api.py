"""API with logins, roles, runs and audit (needs the database)."""

import pytest
from fastapi.testclient import TestClient

import api.main as main
from blocks.library import SearchDocs
from contracts.models import Citation, SearchResult
from records.auth import create_user

USERS = {"crew1": ["crew"], "off1": ["officer"], "master1": ["master", "officer"], "admin1": ["admin"]}
PIN = "2468"


@pytest.fixture
def client(db, monkeypatch):
    for name, roles in USERS.items():
        create_user(name, f"pw-{name}-123", roles, pin=PIN)
    fake = SearchDocs(search_fn=lambda q, t, k: [SearchResult(
        text="t", score=1, citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="q"))])
    monkeypatch.setitem(main.runtime.blocks, "search_docs", fake)
    return TestClient(main.app)


def token(client, name):
    r = client.post("/auth/login", json={"username": name, "password": f"pw-{name}-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_login_required_and_bad_password(client):
    assert client.post("/runs", json={"config_id": "ese_entry_m1"}).status_code == 401
    assert client.post("/auth/login", json={"username": "off1", "password": "nope"}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert client.get("/auth/me", headers=token(client, "off1")).json()["roles"] == ["officer"]


def test_crew_cannot_run_a_draft_agent(client):
    r = client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=token(client, "crew1"))
    assert r.status_code == 403 and "published" in r.text


def test_run_roles_and_audit(client):
    off, master, crew, admin = (token(client, n) for n in ("off1", "master1", "crew1", "admin1"))
    run = client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=off).json()
    rid = run["run_id"]
    assert run["status"] == "waiting_input" and run["current_step"] == "space_details"
    # someone else can't type into this person's run
    assert client.post(f"/runs/{rid}/events", json={"values": {}}, headers=crew).status_code == 403
    assert client.get(f"/runs/{rid}", headers=crew).status_code == 403

    def send(ev, who=off):
        r = client.post(f"/runs/{rid}/events", json=ev, headers=who)
        assert r.status_code == 200, r.text
        return r.json()

    send({"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A", "attendant": "B",
                     "space_type": "deck", "permit_valid_hours": 4}})
    send({"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped", "rescue_ready", "comms"]})
    v = send({"values": {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": 3, "CO": 0, "detector_id": "GAS-001",
                         "calibration_valid_until": "2099-01-01"}})
    # H2S 3 ppm is above the 2.5 ppm entry limit -> NO-GO: on the officers' screen without the crew asking
    assert v["current_step"] == "gas_alert" and v["status"] == "waiting_event"
    assert [r["run_id"] for r in client.get("/runs", headers=master).json()["for_me"]] == [rid]
    v = send({"ack": True, "pin": PIN}, who=master)
    assert v["current_step"] == "fix_atmosphere" and v["status"] == "waiting_input"
    assert client.get("/runs", headers=master).json()["for_me"] == []
    v = send({"choice": "refer"})
    assert v["current_step"] == "escalate_officer" and v["status"] == "waiting_event"
    assert client.post(f"/runs/{rid}/events", json={"ack": True}, headers=crew).status_code == 403
    v = send({"ack": True, "pin": PIN, "by": {"user_id": "999", "roles": ["admin"]}}, who=master)
    assert v["current_step"] == "preconditions"

    events = client.get(f"/audit?run_id={rid}", headers=master).json()
    steps = [e["step"] for e in events]
    assert steps[0] == "run_started" and "atmosphere_check" in steps
    ack = next(e for e in events if e["step"] == "escalate_officer" and "wait" in e["payload"])
    assert ack["payload"]["by"]["username"] == "master1"      # spoofed "by" was overwritten
    assert client.get("/audit", headers=crew).status_code == 403
    logins = client.get("/audit?action=login", headers=master).json()
    assert {e["payload"]["username"] for e in logins} >= {"off1", "master1", "crew1"}
    assert client.get("/audit/verify", headers=admin).json() == {"ok": True, "message": "ok"}


def test_crew_cannot_acknowledge_their_own_escalation(client, monkeypatch):
    published = main.load_config("ese_entry_m1").model_copy(update={"status": "published"})
    monkeypatch.setattr(main, "load_config", lambda config_id: published)
    crew, off = token(client, "crew1"), token(client, "off1")
    rid = client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=crew).json()["run_id"]

    def send(ev, who=crew):
        r = client.post(f"/runs/{rid}/events", json=ev, headers=who)
        assert r.status_code == 200, r.text
        return r.json()

    send({"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A", "attendant": "B",
                     "space_type": "deck", "permit_valid_hours": 4}})
    send({"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped", "rescue_ready", "comms"]})
    v = send({"values": {"O2": 19.5, "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0, "detector_id": "GAS-001",
                         "calibration_valid_until": "2099-01-01"}})
    assert v["current_step"] == "gas_alert" and v["status"] == "waiting_event"
    # the escalation goes to the officer: the crew member running the agent can't clear it
    r = client.post(f"/runs/{rid}/events", json={"ack": True}, headers=crew)
    assert r.status_code == 403
    assert send({"ack": True, "pin": PIN}, who=off)["current_step"] == "fix_atmosphere"


def test_after_the_alert_crew_can_follow_the_procedure(client, monkeypatch):
    from blocks.library import Recover
    asked = []

    def found(query, tags):
        asked.append(tags)
        return [SearchResult(text="Ventilate further.", score=1,
                             citation=Citation(doc_id="SMS-ESE-03", section="6.1", page=2, quote="Ventilate further."))]
    monkeypatch.setitem(main.runtime.blocks, "recover", Recover(procedure_fn=found))
    off, crew, master = token(client, "off1"), token(client, "crew1"), token(client, "master1")
    rid = client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=off).json()["run_id"]

    def send(ev, who=off):
        r = client.post(f"/runs/{rid}/events", json=ev, headers=who)
        assert r.status_code == 200, r.text
        return r.json()

    send({"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A", "attendant": "B",
                     "space_type": "deck", "permit_valid_hours": 4}})
    ticked = {"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped", "rescue_ready", "comms"]}
    bad = {"values": {"O2": 19.5, "CO2": 0.1, "LFL": 0, "H2S": 0, "CO": 0, "detector_id": "GAS-001",
                      "calibration_valid_until": "2099-01-01"}}
    send(ticked)
    assert send(bad)["current_step"] == "gas_alert"
    # the steps are already on screen while the alert waits
    assert client.get(f"/runs/{rid}/procedure", headers=off).json()[0]["citation"]["section"] == "6.1"
    v = send({"ack": True, "pin": PIN}, who=master)
    assert v["current_step"] == "fix_atmosphere"
    assert v["prompt"]["steps"][0]["citation"]["section"] == "6.1"
    v = send({"choice": "steps"})
    assert v["current_step"] == "gas_readings"                               # only a new test clears a NO-GO
    assert v["outputs"]["fix_atmosphere"]["steps"][0]["text"] == "Ventilate further."
    assert asked == [["gas_testing"], ["gas_testing"]]                       # once for the alert, once for this step

    # the steps for an alert are only for people who may see the run, and only while such an alert waits
    assert client.get(f"/runs/{rid}/procedure", headers=off).json() == []
    assert client.get(f"/runs/{rid}/procedure", headers=crew).status_code == 403
