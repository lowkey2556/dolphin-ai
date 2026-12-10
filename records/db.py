"""PostgreSQL connection helpers (psycopg 3).

DATABASE_URL picks the server. DB_SCHEMA (default public) sets the search
path, which tests use to run in a throwaway schema.
"""

import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "db" / "schema.sql"


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def connect(**kwargs) -> psycopg.Connection:
    schema = os.environ.get("DB_SCHEMA", "public")
    return psycopg.connect(database_url(), row_factory=dict_row,
                           options=f"-c search_path={schema}", **kwargs)


def init_db() -> None:
    with connect() as conn:
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
