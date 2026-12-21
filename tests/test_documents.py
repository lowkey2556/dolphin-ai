"""The References card and citations open the approved PDFs through /documents."""

import pytest
from fastapi.testclient import TestClient

from api import main
from records.auth import create_user
from records.db import connect


@pytest.fixture
def client(db):
    create_user("crew1", "pw-crew1-123", ["crew"])
    with connect() as conn:
        for doc_id, tags, path in [("SMS-ESE-03", ["enclosed_space", "gas_testing"], "sms-ese-03-gas-testing-procedure.pdf"),
                                   ("SMS-ER-01", ["engine_room"], "sms-er-01-engine-room-inspection-rounds.pdf"),
                                   ("BAD-01", ["x"], "../../pyproject.toml")]:
            conn.execute("INSERT INTO documents (doc_id, title, tags, revision, source_path, sha256)"
                         " VALUES (%s, %s, %s, 'SAMPLE', %s, 'x')", (doc_id, doc_id + " title", tags, path))
    return TestClient(main.app)


def crew(client):
    r = client.post("/auth/login", json={"username": "crew1", "password": "pw-crew1-123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_documents_by_tag(client):
    h = crew(client)
    assert [d["doc_id"] for d in client.get("/documents?tags=gas_testing", headers=h).json()] == ["SMS-ESE-03"]
    assert len(client.get("/documents", headers=h).json()) == 3
    assert client.get("/documents").status_code == 401


def test_pdf_opens_and_paths_cannot_escape_the_folder(client):
    h = crew(client)
    r = client.get("/documents/SMS-ESE-03/pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert client.get("/documents/BAD-01/pdf", headers=h).status_code == 404
    assert client.get("/documents/NOPE/pdf", headers=h).status_code == 404
