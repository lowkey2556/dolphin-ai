"""FastAPI app (Person A's endpoints for M0). Person B adds builder/runtime routes."""

import os
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException

from blocks.registry import list_blocks
from blocks.validate import validate_config
from contracts.models import AgentConfig, BlockSpec, RuleSetSpec
from rules.registry import list_rule_sets
from stubs.runner import run_stub

CONFIGS = Path(__file__).resolve().parents[1] / "configs"

app = FastAPI(title="Dolphin agent builder API", version="0.1.0")


@app.get("/health")
def health() -> dict:
    db = "not configured"
    url = os.environ.get("DATABASE_URL")
    if url:
        import psycopg
        try:
            with psycopg.connect(url, connect_timeout=3) as conn:
                conn.execute("SELECT 1")
            db = "ok"
        except psycopg.Error as exc:
            db = f"error: {exc.__class__.__name__}"
    return {"api": "ok", "database": db}


@app.get("/blocks", response_model=list[BlockSpec])
def blocks() -> list[BlockSpec]:
    return list_blocks()


@app.get("/rule-sets", response_model=list[RuleSetSpec])
def rule_sets() -> list[RuleSetSpec]:
    return list_rule_sets()


@app.post("/stub/run/{config_id}")
def stub_run(config_id: str) -> dict:
    """M0 smoke test: validate a config from configs/ and run it on stub blocks."""
    path = CONFIGS / f"{config_id}.yaml"
    if not config_id.isidentifier() or not path.exists():
        raise HTTPException(404, f"no config '{config_id}'")
    config = AgentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    errors = validate_config(config)
    if errors:
        raise HTTPException(422, {"errors": errors})
    run = run_stub(config)
    return {"config_id": config.id, "finished": run.finished, "error": run.error, "trace": run.trace}
