"""Restart, transaction and loop guarantees with a real PostgreSQL database."""
import multiprocessing

import pytest
from fastapi.testclient import TestClient

from api.main import app, load_config
from records.audit import read_audit, verify_chain
from records.auth import create_token, create_user
from runtime.runner import GraphRuntime
from runtime.steps import MAX_PASSES_PER_STEP

DETAILS = {"values": {"space_name": "Test", "reason": "survey", "entrants": "A", "attendant": "B",
                      "space_type": "deck", "permit_valid_hours": 4}}


def _start_api(pipe, headers):
    with TestClient(app, headers=headers) as client:
        run = client.post("/runs", json={"config_id": "ese_entry_m1"}).raise_for_status().json()
        path = f"/runs/{run['run_id']}/events"
        client.post(path, json=DETAILS).raise_for_status()
        client.post(path, json={"ticked": []}).raise_for_status()
        pipe.send(client.post(path, json={"choice": "refer"}).raise_for_status().json())
        pipe.recv()  # Stay alive at the wait until the parent kills this process.


def test_kill_api_during_wait(db):
    officer = create_user("officer1", "test-password", ["officer"])
    headers = {"Authorization": "Bearer " + create_token(officer)}
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_start_api, args=(child, headers))
    process.start()
    child.close()
    try:
        assert parent.poll(120), "API did not reach the wait"
        run = parent.recv()
        assert run["status"] == "waiting_event"
    finally:
        process.kill()
        process.join(10)
        parent.close()

    path = "/runs/" + run["run_id"]
    # someone other than the person running the agent answers the escalation
    other = {"Authorization": "Bearer " + create_token(create_user("officer2", "test-password", ["officer"], pin="2468"))}
    with TestClient(app, headers=headers) as client:
        assert client.get(path).json() == run
        assert client.post(path + "/events", json={}, headers=other).status_code == 409
        resumed = client.post(path + "/events", json={"ack": True, "pin": "2468"}, headers=other).raise_for_status().json()
        assert resumed["current_step"] == "preconditions"
        assert resumed["history"] == run["history"]
    assert [e["step"] for e in read_audit(run["run_id"])].count("run_started") == 1
    assert verify_chain()[0]


def test_stale_writer_and_audit_rollback(db, monkeypatch):
    rt = GraphRuntime()
    run = rt.start(load_config("ese_entry_m1"), "1", ["officer"])
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise RuntimeError("audit unavailable")
        patch.setattr("runtime.runner.append_audit", unavailable)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            rt.send(run, DETAILS)
    assert rt.get(run.run_id) == run
    advanced = rt.send(run, DETAILS)
    assert advanced.current == "preconditions"
    with pytest.raises(ValueError, match="changed"):
        rt.send(run, DETAILS)
    assert rt.get(run.run_id) == advanced
    assert [e["step"] for e in read_audit(run.run_id)] == ["run_started", "space_details"]


def test_repeated_timeouts_keep_loop_count(db):
    rt = GraphRuntime()
    run = rt.start(load_config("ese_entry_m1"), "1", ["officer"])
    run = rt.send(rt.send(run, DETAILS), {"ticked": []})
    run = rt.send(run, {"choice": "refer"})
    for _ in range(MAX_PASSES_PER_STEP):
        run = rt.send(run, {"timeout": True})
    saved = GraphRuntime().get(run.run_id)
    assert saved.status == "stopped" and saved.message.startswith("NO-GO")
    assert read_audit(run.run_id)[-1]["payload"]["go"] is False
    with pytest.raises(ValueError, match="stopped"):
        rt.send(saved, {"ack": True})
