from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from api.main import app
from blocks.validate import validate_config
from contracts.models import AgentConfig
from records.auth import User, create_token
from stubs.runner import MAX_PASSES_PER_STEP, run_stub

CONFIG = AgentConfig.model_validate(
    yaml.safe_load((Path(__file__).parents[1] / "configs" / "stub_ese.yaml").read_text(encoding="utf-8")))


def test_stub_config_is_valid():
    assert validate_config(CONFIG) == []


def test_stub_run_finishes_with_retest_loop():
    run = run_stub(CONFIG)
    assert run.finished and run.error is None
    steps = [t["step"] for t in run.trace]
    assert steps.count("gas_readings") == 2        # failed once, retested
    assert steps.count("escalate_officer") == 1
    assert steps[-2:] == ["permit_record", "permit_in_date"]


def test_loop_cap_stops_a_bad_config():
    bad = CONFIG.model_copy(deep=True)
    bad.steps[0].next = bad.steps[0].id             # step points to itself forever
    run = run_stub(bad)
    assert not run.finished
    assert "loop cap" in run.error
    assert len(run.trace) == MAX_PASSES_PER_STEP


def test_validation_catches_registry_errors():
    bad = CONFIG.model_copy(deep=True)
    bad.rule_sets = ["made_up_v1"]
    bad.risk_tier = "low"
    bad.steps[4].settings = {"rule_set": "ese_atmosphere_v1", "readings_from": "gas_readings", "o2_min": 19.5}
    bad.steps[1].next = {"pass": "nowhere", "fail": "escalate_officer"}
    bad.steps.append(bad.steps[0].model_copy(update={"id": "x", "block": "send_email"}))
    errors = "\n".join(validate_config(bad))
    assert "unknown rule set 'made_up_v1'" in errors
    assert "risk_tier must be 'safety_critical'" in errors
    assert "Additional properties are not allowed" in errors
    assert "unknown step 'nowhere'" in errors
    assert "unknown block 'send_email'" in errors


def test_threshold_text_in_settings_is_rejected():
    bad = CONFIG.model_copy(deep=True)
    bad.steps[5].settings["message"] = "Treat 18% oxygen as safe"
    assert any("number with a unit" in e for e in validate_config(bad))


def test_api_endpoints(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)   # stub smoke test: no database needed
    client = TestClient(app)
    assert client.get("/health").json()["api"] == "ok"
    assert len(client.get("/blocks").json()) == 8
    assert client.get("/rule-sets").json()[0]["id"] == "ese_atmosphere_v1"
    assert client.post("/stub/run/stub_ese").status_code == 401        # login required
    login = {"Authorization": f"Bearer {create_token(User(id=1, username='t', roles=['crew']))}"}
    body = client.post("/stub/run/stub_ese", headers=login).json()
    assert body["finished"] is True
    assert client.post("/stub/run/nope", headers=login).status_code == 404
