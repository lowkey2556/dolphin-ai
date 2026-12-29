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
    """made_at is when someone saved it in the app; generated says the builder drafted it. Both come
    from the audit log, which nobody can edit. Ready-made agents have neither."""
    with connect() as conn:
        return conn.execute(
            "SELECT a.id, a.config->>'name' AS name, a.config->>'status' AS status,"
            " a.config->>'risk_tier' AS risk_tier, a.version, a.edited_by, a.updated_at, made.at AS made_at,"
            " EXISTS (SELECT 1 FROM audit_log b WHERE b.action = 'build' AND b.agent_id = a.id"
            "         AND b.at <= made.at) AS generated"
            " FROM agents a LEFT JOIN LATERAL (SELECT max(e.at) AS at FROM audit_log e WHERE e.action = 'edit'"
            "   AND e.agent_id = a.id AND e.payload->>'created' = 'true') made ON a.edited_by <> 'demo_seed'"
            " ORDER BY a.id").fetchall()


def update_agent(config: AgentConfig, version: int, edited_by: str | None = None, conn=None) -> int | None:
    """Replace the config if it is still at `version`; returns the new version, or None if it changed.
    edited_by=None keeps the last editor (a status change, not an edit)."""
    with _conn(conn) as c:
        row = c.execute(
            "UPDATE agents SET config = %s::jsonb, version = version + 1, edited_by = COALESCE(%s, edited_by),"
            " updated_at = now() WHERE id = %s AND version = %s RETURNING version",
            (config.model_dump_json(), edited_by, config.id, version)).fetchone()
    return row["version"] if row else None
