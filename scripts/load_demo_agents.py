"""Load the demo agents in demo/agents/ into the database (DEV/DEMO ONLY).

The five small agents were drafted by the builder (Qwen2.5 7B on a Kaggle GPU)
from plain-language requests and checked by the same validator as every save;
enclosed_space_entry is the hand-written reference agent. Each is saved with
the status the company setting gives (published unless agents_need_approval).
Run:  python scripts/load_demo_agents.py [--replace] [--clear-runs]
--clear-runs deletes saved runs (run_checkpoints) for a clean demo; the audit log keeps every row.
"""

import json
import sys
from pathlib import Path

from blocks.validate import validate_config
from contracts.models import AgentConfig
from records.db import connect, init_db
from records.agents import create_agent
from rules.roles import publish_needs_approval

AGENTS = Path(__file__).resolve().parents[1] / "demo" / "agents"


def main(replace: bool, clear_runs: bool = False) -> None:
    init_db()
    if clear_runs:
        with connect() as conn:
            print(f"cleared {conn.execute('DELETE FROM run_checkpoints').rowcount} runs")
    for path in sorted(AGENTS.glob("*.json")):
        config = AgentConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
        waits = config.risk_tier == "safety_critical" and publish_needs_approval()
        config = config.model_copy(update={"status": "awaiting_approval" if waits else "published"})
        errors = validate_config(config)
        if errors:
            print(f"SKIP {config.id}: {errors}")
            continue
        if replace:
            with connect() as conn:
                conn.execute("DELETE FROM agents WHERE id = %s", (config.id,))
        saved = create_agent(config, user_id="demo_seed")
        print(("loaded " if saved else "exists ") + f"{config.id} ({config.status})")


if __name__ == "__main__":
    main("--replace" in sys.argv, "--clear-runs" in sys.argv)
