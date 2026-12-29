"""PIN for senior roles and the approval log (needs the database)."""

import re

import psycopg
import pytest
from fastapi.testclient import TestClient

import api.main as main
from blocks.library import SearchDocs
from builder.build import assemble
from contracts.models import Citation, SearchResult
from records.auth import create_user
from records.db import connect
from records.second_factor import MAX_FAILURES
from tests.signoff import ese_with_sign_off
from tests.test_builder import ESE_DRAFT

PIN = "2468"
USERS = {"crew1": ["crew"], "builder1": ["builder"], "off1": ["officer"], "chief1": ["chief_officer", "officer"],
         "master1": ["master", "officer"], "admin1": ["admin"], "admin2": ["admin"]}
DEVICE = {"X-Device-Id": "bridge-tablet-2", "User-Agent": "dolphin-test"}


@pytest.fixture
def client(db, monkeypatch, approval_on):   # these tests approve agents, so approval is on
    monkeypatch.setenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS", "1")
    for name, roles in USERS.items():
        create_user(name, f"pw-{name}-123", roles, pin=PIN)
    create_user("nopin1", "pw-nopin1-123", ["master"])                   # senior, no PIN set yet
    fake = SearchDocs(search_fn=lambda q, t, k: [SearchResult(
        text="t", score=1, citation=Citation(doc_id="SMS-ESE-03", section="3.2", page=1, quote="q"))])
    monkeypatch.setitem(main.runtime.blocks, "search_docs", fake)
    return TestClient(main.app, headers=DEVICE)


def token(client, name):
    r = client.post("/auth/login", json={"username": name, "password": f"pw-{name}-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def saved_ese(client) -> str:
    cfg = assemble(ESE_DRAFT, "Guide crew through enclosed space entry and check gas readings").model_dump()
    return client.post("/agents", json=cfg, headers=token(client, "builder1")).json()["id"]


def log(client, **query):
    r = client.get("/approval-log", params=query, headers=token(client, "admin1"))
    assert r.status_code == 200, r.text
    return r.json()


# --- PIN ---

def test_pin_is_hashed_and_needs_the_password(client):
    off = token(client, "off1")
    assert client.put("/auth/pin", json={"password": "wrong", "pin": "1357"}, headers=off).status_code == 403
    for bad in ("12", "abcd", "123456789", "12 34"):
        assert client.put("/auth/pin", json={"password": "pw-off1-123", "pin": bad}, headers=off).status_code == 422
    assert client.put("/auth/pin", json={"password": "pw-off1-123", "pin": "1357"}, headers=off).status_code == 200
    with connect() as conn:
        stored = conn.execute("SELECT pin_hash FROM users WHERE username = 'off1'").fetchone()["pin_hash"]
    assert stored.startswith("scrypt$") and "1357" not in stored
    pin_sets = client.get("/audit?action=pin_set", headers=token(client, "master1")).json()
    assert pin_sets[-1]["payload"]["username"] == "off1" and "pin" not in pin_sets[-1]["payload"]


def test_agent_approval_needs_the_pin_and_is_logged(client):
    aid, m = saved_ese(client), token(client, "master1")
    url = f"/agents/{aid}/approve"
    r = client.post(url, json={"version": 1, "approve": True}, headers=m)
    assert r.status_code == 403 and "PIN" in r.text
    r = client.post(url, json={"version": 1, "approve": True, "pin": "0000"}, headers=m)
    assert r.status_code == 403 and "wrong PIN" in r.text
    assert log(client) == []                                     # nothing approved yet
    r = client.post(url, json={"version": 1, "approve": True, "pin": PIN, "note": "checked"}, headers=m)
    assert r.status_code == 200, r.text
    [row] = log(client, action="agent_approve")
    assert row["target"] == aid and row["username"] == "master1" and row["factor"] == "pin"
    assert row["device_id"] == "bridge-tablet-2" and row["user_agent"] == "dolphin-test" and row["ip"]
    assert row["detail"]["reviewed_version"] == 1 and row["detail"]["note"] == "checked"
    assert "pin" not in row["detail"] and row["at"]


def test_rejection_is_logged(client):
    aid = saved_ese(client)
    r = client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": False, "pin": PIN},
                    headers=token(client, "master1"))
    assert r.json()["status"] == "draft"
    assert [r["action"] for r in log(client, target=aid)] == ["agent_reject"]


def test_senior_without_a_pin_must_set_one_first(client):
    aid, h = saved_ese(client), token(client, "nopin1")
    r = client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN}, headers=h)
    assert r.status_code == 403 and "set a PIN first" in r.text
    client.put("/auth/pin", json={"password": "pw-nopin1-123", "pin": "9753"}, headers=h).raise_for_status()
    r = client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": "9753"}, headers=h)
    assert r.status_code == 200, r.text


def test_wrong_pins_lock_it_and_an_admin_can_reset(client):
    aid, m = saved_ese(client), token(client, "master1")
    url = f"/agents/{aid}/approve"
    for i in range(MAX_FAILURES - 1):
        r = client.post(url, json={"version": 1, "approve": True, "pin": "0000"}, headers=m)
        assert r.status_code == 403 and f"{MAX_FAILURES - 1 - i} tries left" in r.text
    assert client.post(url, json={"version": 1, "approve": True, "pin": "0000"}, headers=m).status_code == 429
    # locked: even the right PIN is refused (wrong tries were saved though each request failed)
    assert client.post(url, json={"version": 1, "approve": True, "pin": PIN}, headers=m).status_code == 429
    # an admin clears it (with their own PIN); the master sets a new one
    assert client.post("/users/master1/pin/reset", json={"reason": "locked"},
                       headers=token(client, "admin1")).status_code == 403          # admin's PIN needed
    r = client.post("/users/master1/pin/reset", json={"pin": PIN, "reason": "locked"}, headers=token(client, "admin1"))
    assert r.status_code == 200, r.text
    assert log(client, action="pin_reset")[0]["target"] == "master1"
    client.put("/auth/pin", json={"password": "pw-master1-123", "pin": "8642"}, headers=m).raise_for_status()
    assert client.post(url, json={"version": 1, "approve": True, "pin": "8642"}, headers=m).status_code == 200


def test_crew_need_no_pin(client):
    # a non-senior role never has to enter a PIN; the roles check is unchanged
    crew = token(client, "crew1")
    assert client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=crew).status_code == 403


# --- runs: escalation acknowledgement and permit decisions ---

DETAILS = {"values": {"space_name": "No. 2 DB", "reason": "survey", "entrants": "A", "attendant": "B",
                      "space_type": "deck", "permit_valid_hours": 4}}
TICKED = {"ticked": ["risk_assessed", "isolated", "ventilated", "vent_stopped", "rescue_ready", "comms"]}


def readings(h2s):
    return {"values": {"O2": 20.9, "CO2": 0.1, "LFL": 0, "H2S": h2s, "CO": 0, "detector_id": "GAS-001",
                       "calibration_valid_until": "2099-01-01"}}


@pytest.fixture
def sign_off(monkeypatch):
    """The agent with the optional permit sign-off."""
    monkeypatch.setattr(main, "load_config", lambda config_id: ese_with_sign_off())


def start(client, who, h2s):
    rid = client.post("/runs", json={"config_id": "ese_entry_m1"}, headers=who).json()["run_id"]
    for ev in (DETAILS, TICKED, readings(h2s)):
        client.post(f"/runs/{rid}/events", json=ev, headers=who).raise_for_status()
    return rid


def test_escalation_ack_needs_the_pin_and_is_logged(client):
    rid = start(client, token(client, "off1"), h2s=3)                  # H2S too high: escalated
    master = token(client, "master1")
    ev = f"/runs/{rid}/events"
    r = client.post(ev, json={"ack": True}, headers=master)
    assert r.status_code == 403 and "PIN" in r.text
    r = client.post(ev, json={"ack": True, "pin": PIN}, headers=master)
    assert r.status_code == 200 and r.json()["current_step"] == "fix_atmosphere"
    [row] = log(client, action="escalation_ack")
    assert row["target"] == rid and row["username"] == "master1" and row["detail"]["step"] == "gas_alert"
    assert row["detail"]["to_roles"] == ["officer"] and row["device_id"] == "bridge-tablet-2"
    # the PIN is kept nowhere: not in the run, its audit rows or the log
    audit = client.get(f"/audit?run_id={rid}", headers=master).json()
    # hashes, ids and fractions of a second are left out: they can hold the same digits by chance
    text = str(audit) + str(client.get(f"/runs/{rid}", headers=master).json())
    assert PIN not in re.sub(r"[0-9a-f]{12,}|\.\d{3,}", "", text.replace(rid, ""))
    # a timeout report is not an acknowledgement: no PIN, no log row
    rid2 = start(client, token(client, "off1"), h2s=3)
    assert client.post(f"/runs/{rid2}/events", json={"timeout": True}, headers=master).status_code == 200
    assert len(log(client, action="escalation_ack")) == 1


def test_permit_decisions_need_the_pin_and_are_logged(client, sign_off):
    off, chief, master = token(client, "off1"), token(client, "chief1"), token(client, "master1")
    rejected = start(client, off, h2s=0)
    r = client.post(f"/runs/{rejected}/events", json={"decision": "reject", "pin": PIN}, headers=master)
    assert r.status_code == 200 and r.json()["current_step"] == "fix_permit"
    rid = start(client, off, h2s=0)
    ev = f"/runs/{rid}/events"
    assert client.get(f"/runs/{rid}", headers=off).json()["current_step"] == "permit_approval"
    assert client.post(ev, json={"decision": "approve"}, headers=chief).status_code == 403
    r = client.post(ev, json={"decision": "approve", "pin": PIN, "comment": "ok"}, headers=chief)
    assert r.status_code == 200 and r.json()["current_step"] == "work_status"   # one sign-off is enough
    for target, expected in ((rejected, ("permit_reject", "master1")), (rid, ("permit_approve", "chief1"))):
        [row] = log(client, target=target)
        assert (row["action"], row["username"]) == expected and row["detail"]["step"] == "permit_approval"


# --- role changes ---

def test_role_change_needs_admin_and_pin_and_is_logged(client):
    admin = token(client, "admin1")
    body = {"roles": ["crew"], "reason": "signed off"}
    assert client.put("/users/off1/roles", json=body | {"pin": PIN}, headers=token(client, "master1")).status_code == 403
    assert client.put("/users/off1/roles", json=body, headers=admin).status_code == 403            # no PIN
    assert client.put("/users/admin1/roles", json=body | {"pin": PIN}, headers=admin).status_code == 403  # self
    assert client.put("/users/off1/roles", json={"roles": ["captain"], "pin": PIN}, headers=admin).status_code == 422
    assert client.put("/users/ghost/roles", json=body | {"pin": PIN}, headers=admin).status_code == 404
    old_officer_token = token(client, "off1")
    r = client.put("/users/off1/roles", json=body | {"pin": PIN}, headers=admin)
    assert r.json() == {"username": "off1", "roles": ["crew"]}
    [row] = log(client, action="role_change")
    assert row["target"] == "off1" and row["username"] == "admin1"
    assert row["detail"] == {"before": ["officer"], "after": ["crew"], "reason": "signed off"}
    # a token from before the change can't confirm senior actions any more
    rid = start(client, token(client, "chief1"), h2s=3)
    r = client.post(f"/runs/{rid}/events", json={"ack": True, "pin": PIN}, headers=old_officer_token)
    assert r.status_code == 403 and "roles have changed" in r.text
    assert token(client, "off1") and client.get("/auth/me", headers=token(client, "off1")).json()["roles"] == ["crew"]


# --- reading the log ---

def test_only_master_and_admin_read_the_log(client):
    for name in ("master1", "admin1"):
        assert client.get("/approval-log", headers=token(client, name)).status_code == 200
    for name in ("off1", "chief1", "crew1", "builder1"):
        assert client.get("/approval-log", headers=token(client, name)).status_code == 403
    assert client.get("/approval-log").status_code == 401
    assert client.get("/approval-log?action=nonsense", headers=token(client, "admin1")).status_code == 422


def test_log_is_append_only(client):
    aid = saved_ese(client)
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                headers=token(client, "master1")).raise_for_status()
    for sql in ("UPDATE approval_log SET username = 'someone'", "DELETE FROM approval_log",
                "TRUNCATE approval_log"):
        with pytest.raises(psycopg.errors.RaiseException, match="approval_log is append-only"):
            with connect() as conn:
                conn.execute(sql)
    assert log(client)[0]["username"] == "master1"


def test_log_row_and_change_commit_together(client, monkeypatch):
    aid = saved_ese(client)

    def unavailable(*args, **kwargs):
        raise RuntimeError("log unavailable")
    monkeypatch.setattr(main, "append_approval", unavailable)
    with pytest.raises(RuntimeError):
        client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True, "pin": PIN},
                    headers=token(client, "master1"))
    assert client.get(f"/agents/{aid}", headers=token(client, "builder1")).json()["config"]["status"] == \
        "awaiting_approval"


# --- the runs list (the app's "My runs" and "Needs me" screens) ---

def test_runs_list_shows_my_runs_and_what_waits_on_me(client, sign_off):
    off, chief, crew = token(client, "off1"), token(client, "chief1"), token(client, "crew1")
    permit = start(client, off, h2s=0)                         # waits for the chief officer's approval
    alert = start(client, off, h2s=3)                          # escalated to officers
    mine = client.get("/runs", headers=off).json()
    assert {r["run_id"] for r in mine["mine"]} == {permit, alert} and mine["for_me"] == []
    assert mine["mine"][0]["owner"] == "off1" and mine["mine"][0]["agent_id"] == "ese_entry_m1"
    waiting = {r["run_id"]: r["current_step"] for r in client.get("/runs", headers=chief).json()["for_me"]}
    assert waiting == {permit: "permit_approval", alert: "gas_alert"}
    assert client.get(f"/runs/{permit}", headers=chief).status_code == 200
    assert client.get("/runs", headers=crew).json() == {"mine": [], "for_me": []}
    assert client.get(f"/runs/{permit}", headers=crew).status_code == 403


def test_run_view_says_whose_run_it_is(client):
    off, chief = token(client, "off1"), token(client, "chief1")
    rid = start(client, off, h2s=0)
    assert client.get(f"/runs/{rid}", headers=off).json()["yours"] is True
    view = client.get(f"/runs/{rid}", headers=chief).json()
    assert view["yours"] is False and view["agent_name"].startswith("Enclosed space entry")
