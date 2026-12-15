"""write_audit(): Person A's implementation of the contract. Append-only.

Rows can't be updated or deleted (database trigger). Each row stores the
previous row's hash and its own, so verify_chain() can detect tampering by
anyone who bypasses the trigger (e.g. a superuser).
"""

import hashlib
import json
from datetime import timezone
from typing import Any

from contracts.models import AuditEvent
from records.db import connect

GENESIS = "0" * 64
_LOCK_KEY = 0x0D01_A0D1  # advisory lock serialising appends to the chain


def _canonical(event: AuditEvent) -> str:
    return json.dumps({
        "action": event.action, "run_id": event.run_id, "user_id": event.user_id, "agent_id": event.agent_id,
        "step": event.step, "payload": event.payload,
        "at": event.at.astimezone(timezone.utc).isoformat(),
    }, sort_keys=True, separators=(",", ":"), default=str)


def _hash(prev_hash: str, body: str) -> str:
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def write_audit(event: AuditEvent) -> None:
    with connect() as conn:
        append_audit(conn, event)


def append_audit(conn, event: AuditEvent) -> None:
    """Append inside the caller's transaction, alongside the run checkpoint."""
    body = _canonical(event)
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
    row = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else GENESIS
    data = json.loads(body)
    conn.execute(
        "INSERT INTO audit_log (action, run_id, user_id, agent_id, step, payload, at, prev_hash, hash)"
        " VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)",
        (event.action, event.run_id, event.user_id, event.agent_id, event.step,
         json.dumps(data["payload"]), data["at"], prev, _hash(prev, body)),
    )


def read_audit(run_id: str | None = None, action: str | None = None) -> list[dict]:
    """All rows in order, optionally only one run's and/or one action's."""
    where: list[str] = []
    params: list[Any] = []
    for column, value in (("run_id", run_id), ("action", action)):
        if value is not None:
            where.append(f"{column} = %s")
            params.append(value)
    sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id"
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def verify_chain() -> tuple[bool, str]:
    prev = GENESIS
    for row in read_audit():
        event = AuditEvent(action=row["action"], run_id=row["run_id"], user_id=row["user_id"], agent_id=row["agent_id"],
                           step=row["step"], payload=row["payload"], at=row["at"])
        if row["prev_hash"] != prev or row["hash"] != _hash(prev, _canonical(event)):
            return False, f"audit chain broken at id {row['id']}"
        prev = row["hash"]
    return True, "ok"
