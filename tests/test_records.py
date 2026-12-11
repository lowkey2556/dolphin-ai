from datetime import datetime, timezone

import psycopg
import pytest

from contracts.models import AuditEvent
from records import auth
from records.audit import read_audit, verify_chain, write_audit
from records.db import connect


def event(step="s1", payload=None, run_id="run-1"):
    return AuditEvent(action="run_step", run_id=run_id, user_id="7", agent_id="stub_ese", step=step,
                      payload=payload or {"outcome": "pass", "O2": 20.9}, at=datetime.now(timezone.utc))


# --- audit log ---

def test_event_outside_a_run_is_logged_and_filterable(db):
    write_audit(event("a"))
    write_audit(AuditEvent(action="login", user_id="7", agent_id="-", step="login",
                           payload={"username": "u"}, at=datetime.now(timezone.utc)))
    rows = read_audit(action="login")
    assert len(rows) == 1 and rows[0]["run_id"] is None
    assert verify_chain() == (True, "ok")

def test_write_and_read_audit(db):
    write_audit(event("a"))
    write_audit(event("b", {"nested": {"x": [1, 2.5, "y"]}}))
    rows = read_audit("run-1")
    assert [r["step"] for r in rows] == ["a", "b"]
    assert rows[1]["payload"] == {"nested": {"x": [1, 2.5, "y"]}}
    assert verify_chain() == (True, "ok")


@pytest.mark.parametrize("sql", [
    "UPDATE audit_log SET step = 'x'",
    "DELETE FROM audit_log",
    "TRUNCATE audit_log",
])
def test_audit_log_is_append_only(db, sql):
    write_audit(event())
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        with connect() as conn:
            conn.execute(sql)
    assert len(read_audit()) == 1


def test_tampering_breaks_the_chain(db):
    for s in ("a", "b", "c"):
        write_audit(event(s))
    with connect() as conn:   # a superuser bypassing the trigger
        conn.execute("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only")
        conn.execute("UPDATE audit_log SET payload = '{\"outcome\": \"fail\"}' WHERE step = 'b'")
        conn.execute("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only")
    ok, msg = verify_chain()
    assert not ok and "broken" in msg


# --- logins ---

def test_password_hash_roundtrip():
    h = auth.hash_password("correct horse")
    assert auth.verify_password("correct horse", h)
    assert not auth.verify_password("wrong", h)
    assert auth.hash_password("correct horse") != h       # salted


def test_login_and_token(db):
    auth.create_user("off1", "pw-officer-1", ["officer"])
    user = auth.authenticate("off1", "pw-officer-1")
    token = auth.create_token(user)
    back = auth.decode_token(token)
    assert back.username == "off1" and back.roles == ["officer"]


@pytest.mark.parametrize("username,password", [("off1", "wrong"), ("nobody", "pw-officer-1")])
def test_bad_login_same_error(db, username, password):
    auth.create_user("off1", "pw-officer-1", ["officer"])
    with pytest.raises(auth.AuthError, match="invalid username or password"):
        auth.authenticate(username, password)


def test_inactive_user_cannot_log_in(db):
    auth.create_user("gone", "pw-gone-1", ["crew"])
    with connect() as conn:
        conn.execute("UPDATE users SET active = false WHERE username = 'gone'")
    with pytest.raises(auth.AuthError):
        auth.authenticate("gone", "pw-gone-1")


def test_unknown_role_rejected(db):
    with pytest.raises(ValueError, match="unknown roles"):
        auth.create_user("x", "pw", ["captain_of_the_universe"])


def test_expired_and_tampered_tokens_rejected():
    user = auth.User(id=1, username="u", roles=["crew"])
    with pytest.raises(auth.AuthError, match="Expired"):
        auth.decode_token(auth.create_token(user, hours=-1))
    token = auth.create_token(user)
    head, body, sig = token.split(".")
    with pytest.raises(auth.AuthError):
        auth.decode_token(f"{head}.{body}.{sig[:-2]}xx")
