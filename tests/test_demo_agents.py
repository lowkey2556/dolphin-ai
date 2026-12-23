"""The demo agents in demo/agents/ pass the same checks as any saved agent."""

import json
from pathlib import Path

import pytest

from blocks.validate import validate_config
from contracts.models import AgentConfig
from scripts.generate_agents import load_jobs

FILES = sorted((Path(__file__).resolve().parents[1] / "demo" / "agents").glob("*.json"))


def test_there_are_demo_agents_with_unique_ids():
    ids = [json.loads(f.read_text(encoding="utf-8"))["id"] for f in FILES]
    assert len(ids) >= 5 and len(set(ids)) == len(ids)


@pytest.mark.parametrize("path", FILES, ids=[f.stem for f in FILES])
def test_demo_agent_is_valid(path):
    config = AgentConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert validate_config(config) == []
    assert "hand-written" not in config.name.lower() and "m1" not in config.id


def test_every_job_has_generated_steps_that_match_it():
    saved = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in FILES}
    jobs = {j.id: j for j in load_jobs()}
    assert set(saved) == set(jobs)
    for id_, job in jobs.items():        # an edited job needs: python scripts/generate_agents.py <id>
        assert (saved[id_]["name"], saved[id_]["purpose"], saved[id_]["roles_allowed"]) == (
            job.name, job.request, job.roles_allowed), id_
