"""Saved agents: create, read, and versioned updates. The API checks and audits every change.

Every function takes an optional open connection, so the API can write the
change and its audit row (records.audit.append_audit) in one transaction.
"""

from contextlib import contextmanager

from contracts.models import AgentConfig
from records.db import connect


@contextmanager
def _conn(conn=None):
    if conn is not None:
        yield conn
    else:
        with connect() as own:
            yield own


def create_agent(config: AgentConfig, user_id: str, conn=None) -> bool:
    """Save a new agent. False if the id is taken."""
    with _conn(conn) as c:
        cur = c.execute(
            "INSERT INTO agents (id, config, edited_by) VALUES (%s, %s::jsonb, %s) ON CONFLICT (id) DO NOTHING",
            (config.id, config.model_dump_json(), user_id))
        return cur.rowcount == 1


def get_agent(agent_id: str, conn=None, for_update: bool = False) -> dict | None:
    """for_update=True locks the row until the caller's transaction ends."""
    sql = "SELECT id, config, version, edited_by, updated_at FROM agents WHERE id = %s"
    with _conn(conn) as c:
        row = c.execute(sql + (" FOR UPDATE" if for_update else ""), (agent_id,)).fetchone()
    if row:
        row["config"] = AgentConfig.model_validate(row["config"])
    return row


def list_agents() -> list[dict]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, config->>'name' AS name, config->>'status' AS status, config->>'risk_tier' AS risk_tier,"
            " version, edited_by, updated_at FROM agents ORDER BY id").fetchall()


def update_agent(config: AgentConfig, version: int, edited_by: str | None = None, conn=None) -> int | None:
    """Replace the config if it is still at `version`; returns the new version, or None if it changed.
    edited_by=None keeps the last editor (a status change, not an edit)."""
    with _conn(conn) as c:
        row = c.execute(
            "UPDATE agents SET config = %s::jsonb, version = version + 1, edited_by = COALESCE(%s, edited_by),"
            " updated_at = now() WHERE id = %s AND version = %s RETURNING version",
            (config.model_dump_json(), edited_by, config.id, version)).fetchone()
    return row["version"] if row else None
