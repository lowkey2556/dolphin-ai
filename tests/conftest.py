"""Shared fixtures. DB tests run in a throwaway schema and are skipped
when DATABASE_URL is not set (run them inside docker compose, or point
DATABASE_URL at the compose database on localhost:5432)."""

import os
import secrets

import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 32)


@pytest.fixture
def db(monkeypatch):
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL not set")
    import psycopg

    from records.db import init_db

    schema = "test_" + secrets.token_hex(6)
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    monkeypatch.setenv("DB_SCHEMA", schema)
    init_db()
    yield schema
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA "{schema}" CASCADE')


@pytest.fixture
def approval_on(monkeypatch):
    """Company setting agents_need_approval switched on: safety-critical agents wait for the master."""
    import rules.roles

    on = rules.roles.load_role_settings().model_copy(update={"agents_need_approval": True})
    monkeypatch.setattr(rules.roles, "load_role_settings", lambda *a, **k: on)
