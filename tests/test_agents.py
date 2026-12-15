"""Saved agents: save, edit, approve, publish (needs the database)."""

import pytest
from fastapi.testclient import TestClient

import api.main as main
from builder.build import assemble
from records.auth import create_user
from tests.test_builder import ESE_DRAFT, TRAINING_DRAFT, TRAINING_REQUEST

ESE_REQUEST = "Guide crew through enclosed space entry and check gas readings before the permit"
USERS = {"crew1": ["crew"], "builder1": ["builder"], "off1": ["officer"],
         "master1": ["master"], "master2": ["master"]}


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DOLPHIN_ALLOW_DRAFT_RULE_SETS", "1")   # all sample rule sets are drafts for now
    for name, roles in USERS.items():
        create_user(name, f"pw-{name}-123", roles)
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


def test_safety_critical_agent_waits_for_the_master(client):
    cfg = ese()
    cfg["status"] = "published"                                # the client can't publish it
    saved = client.post("/agents", json=cfg, headers=token(client, "builder1")).json()
    assert saved["status"] == "awaiting_approval"
    aid = saved["id"]
    assert client.post("/runs", json={"config_id": aid}, headers=token(client, "crew1")).status_code == 403
    # only the master approves (company setting agent_publish)
    decide = {"version": 1, "approve": True}
    assert client.post(f"/agents/{aid}/approve", json=decide, headers=token(client, "off1")).status_code == 403
    r = client.post(f"/agents/{aid}/approve", json=decide, headers=token(client, "master1"))
    assert r.status_code == 200, r.text
    assert r.json() == {"id": aid, "version": 2, "status": "published"}
    run = client.post("/runs", json={"config_id": aid}, headers=token(client, "crew1"))
    assert run.status_code == 200 and run.json()["current_step"] == "space_details"
    assert actions(client, aid) == ["edit", "approve", "publish"]


def test_nobody_approves_their_own_change(client):
    aid = client.post("/agents", json=ese(), headers=token(client, "master1")).json()["id"]
    r = client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True},
                    headers=token(client, "master1"))
    assert r.status_code == 403
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True},
                       headers=token(client, "master2")).status_code == 200


def test_edit_sends_it_back_and_stale_approval_is_refused(client):
    b, m = token(client, "builder1"), token(client, "master1")
    aid = client.post("/agents", json=ese(), headers=b).json()["id"]
    client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True}, headers=m)
    edited = client.get(f"/agents/{aid}", headers=b).json()["config"]
    edited["name"] = "Enclosed space entry (edited)"
    r = client.put(f"/agents/{aid}?version=2", json=edited, headers=b)
    assert r.json() == {"id": aid, "version": 3, "status": "awaiting_approval"}
    assert client.put(f"/agents/{aid}?version=2", json=edited, headers=b).status_code == 409
    # the master reviewed version 1, not the edit: refused
    assert client.post(f"/agents/{aid}/approve", json={"version": 1, "approve": True},
                       headers=m).status_code == 409
    r = client.post(f"/agents/{aid}/approve", json={"version": 3, "approve": False, "note": "check the name"},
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
    assert client.post("/agents", json=ese(), headers=token(client, "crew1")).status_code == 403


def test_ids_are_unique(client):
    b = token(client, "builder1")
    assert client.post("/agents", json=ese(), headers=b).status_code == 200
    assert client.post("/agents", json=ese(), headers=b).status_code == 409
    taken = ese() | {"id": "ese_entry_m1"}                     # a hand-written config's id
    assert client.post("/agents", json=taken, headers=b).status_code == 409
    renamed = ese() | {"id": "something_else"}
    aid = ese()["id"]
    assert client.put(f"/agents/{aid}?version=1", json=renamed, headers=b).status_code == 422
