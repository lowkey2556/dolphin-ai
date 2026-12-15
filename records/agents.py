"""Saved agents: create, read, and versioned updates. The API checks and audits every change."""

from contracts.models import AgentConfig
from records.db import connect


def create_agent(config: AgentConfig, user_id: str) -> bool:
    """Save a new agent. False if the id is taken."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO agents (id, config, edited_by) VALUES (%s, %s::jsonb, %s) ON CONFLICT (id) DO NOTHING",
            (config.id, config.model_dump_json(), user_id))
        return cur.rowcount == 1


def get_agent(agent_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, config, version, edited_by, updated_at FROM agents WHERE id = %s",
                           (agent_id,)).fetchone()
    if row:
        row["config"] = AgentConfig.model_validate(row["config"])
    return row


def list_agents() -> list[dict]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, config->>'name' AS name, config->>'status' AS status, config->>'risk_tier' AS risk_tier,"
            " version, edited_by, updated_at FROM agents ORDER BY id").fetchall()


def update_agent(config: AgentConfig, version: int, edited_by: str | None = None) -> int | None:
    """Replace the config if it is still at `version`; returns the new version, or None if it changed.
    edited_by=None keeps the last editor (a status change, not an edit)."""
    with connect() as conn:
        row = conn.execute(
            "UPDATE agents SET config = %s::jsonb, version = version + 1, edited_by = COALESCE(%s, edited_by),"
            " updated_at = now() WHERE id = %s AND version = %s RETURNING version",
            (config.model_dump_json(), edited_by, config.id, version)).fetchone()
    return row["version"] if row else None
