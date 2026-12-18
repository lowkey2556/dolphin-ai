"""Approval log: who approved, rejected, acknowledged or changed roles, when and from where.

Rows are written in the same transaction as the change they record, and the
table is append-only (database trigger), like audit_log.
"""

from typing import Any

from pydantic import BaseModel
from psycopg.types.json import Jsonb

from records.auth import User
from records.db import connect

ACTIONS = ("agent_approve", "agent_reject", "permit_approve", "permit_reject",
           "escalation_ack", "role_change", "pin_reset")


class Origin(BaseModel):
    """Where a request came from. device_id and forwarded_for are as the client or proxy sent them."""
    ip: str | None = None
    forwarded_for: str | None = None
    device_id: str | None = None
    user_agent: str | None = None


def append_approval(conn, action: str, target: str, user: User, factor: str, origin: Origin,
                    detail: dict | None = None) -> None:
    if action not in ACTIONS:
        raise ValueError(f"unknown approval action '{action}'")
    conn.execute(
        "INSERT INTO approval_log (action, target, detail, user_id, username, roles, factor,"
        " ip, forwarded_for, device_id, user_agent) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (action, target, Jsonb(detail or {}), str(user.id), user.username, user.roles, factor,
         origin.ip, origin.forwarded_for, origin.device_id, origin.user_agent))


def read_approval_log(action: str | None = None, target: str | None = None,
                      username: str | None = None, limit: int = 500) -> list[dict]:
    """Newest first."""
    where: list[str] = []
    params: list[Any] = []
    for column, value in (("action", action), ("target", target), ("username", username)):
        if value is not None:
            where.append(f"{column} = %s")
            params.append(value)
    sql = ("SELECT * FROM approval_log" + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY id DESC LIMIT %s")
    with connect() as conn:
        return conn.execute(sql, [*params, limit]).fetchall()
