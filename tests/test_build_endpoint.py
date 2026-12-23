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


def test_crew_can_build(monkeypatch):
    client, audit = client_as(monkeypatch, ["crew"])       # anyone on board can build (2026-12-18)
    try:
        assert client.post("/builds", json={"request": "x"}).status_code == 200
    finally:
        main.app.dependency_overrides.clear()
    assert len(audit) == 1 and audit[0].action == "build"


def test_generate_returns_a_draft_audits_it_and_saves_nothing(monkeypatch):
    from builder.generate import Generated
    client, audit = client_as(monkeypatch, ["crew"])
    config = main.load_config("ese_entry_m1")
    monkeypatch.setattr(main, "_saved", lambda agent_id: {"config": config, "version": 3, "edited_by": "7"})
    monkeypatch.setattr(main, "generate_steps", lambda job: Generated(config=config, notes=[job.request]))
    try:
        mine = client.post(f"/agents/{config.id}/generate")
        monkeypatch.setattr(main, "_saved", lambda agent_id: {"config": config, "version": 3, "edited_by": "8"})
        other = client.post(f"/agents/{config.id}/generate")
    finally:
        main.app.dependency_overrides.clear()
    assert mine.status_code == 200 and mine.json()["notes"] == [config.purpose]
    assert other.status_code == 403                      # crew can't redo someone else's agent
    assert [(a.action, a.step) for a in audit] == [("build", "generate")]
