"""POST /builds: role-checked, and every build is written to the audit log (no DB needed)."""

from fastapi.testclient import TestClient

import api.main as main
from api.deps import current_user
from contracts.models import BuildResult, Question
from records.auth import User


def client_as(monkeypatch, roles):
    audit = []
    monkeypatch.setattr(main, "write_audit", audit.append)
    monkeypatch.setattr(main, "build_agent", lambda request, answers: BuildResult(
        config=None, questions=[Question(id="space_types", text="Deck or engine?")], errors=[]))
    main.app.dependency_overrides[current_user] = lambda: User(id=7, username="u", roles=roles)
    return TestClient(main.app), audit


def test_build_is_audited(monkeypatch):
    client, audit = client_as(monkeypatch, ["builder"])
    try:
        r = client.post("/builds", json={"request": "enclosed space entry agent"})
    finally:
        main.app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["questions"][0]["id"] == "space_types"
    assert len(audit) == 1 and audit[0].action == "build" and audit[0].user_id == "7"
    assert audit[0].payload["request"] == "enclosed space entry agent"


def test_quick_mode_uses_the_small_model_builder(monkeypatch):
    client, audit = client_as(monkeypatch, ["crew"])
    monkeypatch.setattr(main, "quick_build", lambda request: BuildResult(config=None, questions=[], errors=["quick"]))
    try:
        assert client.post("/builds", json={"request": "x", "mode": "quick"}).json()["errors"] == ["quick"]
        assert client.post("/builds", json={"request": "x"}).json()["errors"] == []      # the old way is the default
        assert client.post("/builds", json={"request": "x", "mode": "other"}).status_code == 422
    finally:
        main.app.dependency_overrides.clear()
    assert [a.payload["mode"] for a in audit] == ["quick", "detailed"]


def test_crew_can_build(monkeypatch):
    client, audit = client_as(monkeypatch, ["crew"])       # anyone on board can build (2026-12-18)
    try:
        assert client.post("/builds", json={"request": "x"}).status_code == 200
    finally:
        main.app.dependency_overrides.clear()
    assert len(audit) == 1 and audit[0].action == "build"
