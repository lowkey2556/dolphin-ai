"""Dolphin builder and run API."""

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

from api.deps import current_user, require_roles
from blocks.registry import list_blocks
from builder.build import _allow_drafts, build_agent, stated_limits
from blocks.validate import validate_config
from contracts.models import AgentConfig, AuditEvent, BlockSpec, BuildResult, RuleSetSpec, SearchResult
from runtime.runner import GraphRuntime
from records.agents import create_agent, get_agent, list_agents, update_agent
from records.audit import append_audit, read_audit, verify_chain, write_audit
from records.auth import AuthError, User, authenticate, create_token
from records.db import connect
from rules.registry import list_rule_sets
from rules.roles import approvers_for, load_role_settings, publish_needs_approval
from stubs.runner import run_stub

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
SUPERVISORS = ("officer", "master", "admin")
PREVIEW_ROLES = ("builder", "officer", "master", "admin")   # may run draft configs and edit any agent
# Anyone logged in may build and save agents (decided 2026-12-18).


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("DATABASE_URL"):
        from records.db import init_db
        init_db()
    if os.environ.get("WARM_UP_MODELS") == "1":       # set in docker-compose, off in tests
        import threading
        from knowledge.search import warm_up
        threading.Thread(target=warm_up, daemon=True, name="warm-up-models").start()
    yield


app = FastAPI(title="Dolphin agent builder API", version="0.2.0", lifespan=lifespan)
runtime = GraphRuntime()


def hand_written(config_id: str) -> AgentConfig | None:
    """A config from configs/ (reviewed in the repository), or None."""
    path = CONFIGS / f"{config_id}.yaml"
    if config_id.isidentifier() and path.exists():
        return AgentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    return None


def load_config(config_id: str) -> AgentConfig:
    """A hand-written config from configs/, else a saved agent (saving refuses ids used here)."""
    if (config := hand_written(config_id)) is not None:
        return config
    if config_id.isidentifier() and os.environ.get("DATABASE_URL") and (row := get_agent(config_id)):
        return row["config"]
    raise HTTPException(404, f"no config '{config_id}'")


@app.get("/health")
def health() -> dict:
    db = "not configured"
    if os.environ.get("DATABASE_URL"):
        import psycopg
        from records.db import connect
        try:
            with connect(connect_timeout=3) as conn:
                conn.execute("SELECT 1")
            db = "ok"
        except psycopg.Error as exc:
            db = f"error: {exc.__class__.__name__}"
    return {"api": "ok", "database": db}


# --- registries (read by the builder) ---

@app.get("/blocks", response_model=list[BlockSpec])
def blocks() -> list[BlockSpec]:
    return list_blocks()


@app.get("/rule-sets", response_model=list[RuleSetSpec])
def rule_sets() -> list[RuleSetSpec]:
    return list_rule_sets()


# --- logins ---

class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/auth/login")
def login(body: LoginRequest) -> dict:
    try:
        user = authenticate(body.username, body.password)
    except AuthError as exc:
        raise HTTPException(401, str(exc)) from exc
    write_audit(AuditEvent(action="login", user_id=str(user.id), agent_id="-", step="login",
                           payload={"username": user.username, "roles": user.roles},
                           at=datetime.now(timezone.utc)))
    return {"access_token": create_token(user), "token_type": "bearer", "roles": user.roles}


@app.get("/auth/me", response_model=User)
def me(user: User = Depends(current_user)) -> User:
    return user


# --- search ---

@app.get("/search", response_model=list[SearchResult])
def search_docs(q: str, tags: list[str] = Query(default=[]), k: int = Query(default=5, ge=1, le=10),
                user: User = Depends(current_user)) -> list[SearchResult]:
    from knowledge.search import search
    return search(q, tags, k)


# --- runs ---

class StartRun(BaseModel):
    config_id: str


@app.post("/runs")
def start_run(body: StartRun, user: User = Depends(current_user)) -> dict:
    config = load_config(body.config_id)
    errors = validate_config(config)
    if errors:
        raise HTTPException(422, {"errors": errors})
    if not set(user.roles) & set(config.roles_allowed):
        raise HTTPException(403, f"agent is for roles {config.roles_allowed}")
    if config.status != "published" and not _previews(user):
        raise HTTPException(403, f"agent is {config.status}; crew can only run published agents")
    # roles.yaml agent_publish: the master approves a safety-critical agent before anyone uses it.
    # Previews of unpublished agents are for low-risk saved agents and the hand-written configs only.
    if (config.status != "published" and config.risk_tier == "safety_critical"
            and hand_written(body.config_id) is None):
        raise HTTPException(403, f"agent is {config.status}; a safety-critical agent can't be run "
                                 f"until {approvers_for('agent_publish')} approve it")
    return runtime.start(config, user_id=str(user.id), user_roles=user.roles).view()


def _get_run(run_id: str):
    run = runtime.get(run_id)
    if run is None:
        raise HTTPException(404, "no such run")
    return run


@app.get("/runs/{run_id}")
def get_run(run_id: str, user: User = Depends(current_user)) -> dict:
    run = _get_run(run_id)
    if run.user_id != str(user.id) and not set(user.roles) & set(SUPERVISORS):
        raise HTTPException(403, "not your run")
    return run.view()


@app.post("/runs/{run_id}/events")
def send_event(run_id: str, event: dict, user: User = Depends(current_user)) -> dict:
    run = _get_run(run_id)
    if run.current is None:
        raise HTTPException(409, f"run is {run.status}")
    step = next(s for s in run.config.steps if s.id == run.current)
    owner = run.user_id == str(user.id)
    if run.status == "waiting_event":
        to_roles = step.settings.get("to_roles", [])
        allowed = set(to_roles) | set(SUPERVISORS)
        # A wait sent to named roles (e.g. an escalation to the officer) is answered
        # by those roles; the person running the agent can't acknowledge it for them.
        if not set(user.roles) & allowed and (to_roles or not owner):
            raise HTTPException(403, f"only {sorted(allowed)} can answer this wait")
        # shortcut: no automatic timers yet, so only supervisors may report a timeout; drop when timers exist
        if event.get("timeout") and not set(user.roles) & set(SUPERVISORS):
            raise HTTPException(403, "only an officer can report a timeout")
        if owner and step.wait and step.wait.for_event == "escalation_ack":
            raise HTTPException(403, "someone else must answer this escalation, not the person running the agent")
    elif step.block != "approval" and not owner:
        raise HTTPException(403, "only the person running the agent can enter this step")
    # "by" always comes from the token; a client-supplied "by" is overwritten.
    event = {**event, "by": {"user_id": str(user.id), "username": user.username, "roles": user.roles}}
    try:
        return runtime.send(run, event).view()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


# --- builder ---

class BuildRequest(BaseModel):
    request: str
    answers: dict[str, str] | None = None


@app.post("/builds", response_model=BuildResult)
def build(body: BuildRequest, user: User = Depends(current_user)) -> BuildResult:
    """Draft an agent from a request. Nothing is saved; every build is audited."""
    result = build_agent(body.request, body.answers)
    cfg = result.config
    write_audit(AuditEvent(
        action="build", user_id=str(user.id), agent_id=cfg.id if cfg else "(none)", step="build",
        payload={"request": body.request, "answers": body.answers or {},
                 "questions": [q.id for q in result.questions], "errors": result.errors,
                 "risk_tier": cfg.risk_tier if cfg else None},
        at=datetime.now(timezone.utc)))
    return result


# --- saved agents: save, edit, approve, publish (all audited) ---

def _checked(config: AgentConfig, saved: AgentConfig | None = None) -> AgentConfig:
    """Same rules as the builder, so editing can't get round them. Status is set here, never by the client."""
    limits = stated_limits(config.purpose)
    if limits:
        raise HTTPException(422, {"errors": [f"purpose states its own limits ({', '.join(limits)}); "
                                             "limits come only from approved rule sets"]})
    critical = config.risk_tier == "safety_critical"
    waits = critical and publish_needs_approval()     # company setting agents_need_approval
    config = config.model_copy(update={"status": "awaiting_approval" if waits else "published"})
    errors = validate_config(config)
    if saved is not None and saved.risk_tier == "safety_critical" and not critical:
        errors.append("this agent is safety-critical; an edit can't lower its risk tier")
    drafts = {r.id for r in list_rule_sets() if r.status == "draft"}
    if not _allow_drafts(None):
        errors += [f"rule set '{r}' is a draft; it must be approved before agents can use it"
                   for r in config.rule_sets if r in drafts]
    if errors:
        raise HTTPException(422, {"errors": errors})
    return config


def _audit_agent(conn, action: str, user: User, config: AgentConfig, version: int, **extra) -> None:
    """Audit row in the same transaction as the change: both are saved, or neither."""
    append_audit(conn, AuditEvent(action=action, user_id=str(user.id), agent_id=config.id, step=action,
                                  payload={"version": version, "status": config.status, **extra},
                                  at=datetime.now(timezone.utc)))


def _previews(user: User) -> bool:
    return bool(set(user.roles) & set(PREVIEW_ROLES))


def _saved(agent_id: str, conn=None, for_update: bool = False) -> dict:
    row = get_agent(agent_id, conn, for_update)
    if row is None:
        raise HTTPException(404, f"no saved agent '{agent_id}'")
    return row


@app.post("/agents")
def save_agent(config: AgentConfig, user: User = Depends(current_user)) -> dict:
    """Save a built agent. It publishes straight away, unless the company makes
    safety-critical agents wait for approval (agents_need_approval)."""
    config = _checked(config)
    if (CONFIGS / f"{config.id}.yaml").exists():
        raise HTTPException(409, f"an agent called '{config.id}' already exists")
    with connect() as conn:
        if not create_agent(config, str(user.id), conn):
            raise HTTPException(409, f"an agent called '{config.id}' already exists")
        _audit_agent(conn, "edit", user, config, 1, created=True, saved_config=config.model_dump())
        if config.status == "published":
            _audit_agent(conn, "publish", user, config, 1)
    return {"id": config.id, "version": 1, "status": config.status}


@app.get("/agents")
def agents(user: User = Depends(current_user)) -> list[dict]:
    rows = list_agents()
    return rows if _previews(user) else [r for r in rows if r["status"] == "published"]


@app.get("/agents/{agent_id}")
def agent(agent_id: str, user: User = Depends(current_user)) -> dict:
    row = _saved(agent_id)
    if row["config"].status != "published" and not _previews(user):
        raise HTTPException(404, f"no saved agent '{agent_id}'")   # crew only see published agents
    return row


@app.put("/agents/{agent_id}")
def edit_agent(agent_id: str, config: AgentConfig, version: int,
               user: User = Depends(current_user)) -> dict:
    """Replace a saved agent. Crew edit their own agents; builders and officers edit any.
    With agents_need_approval on, an edit to a safety-critical agent sends it back for approval."""
    if config.id != agent_id:
        raise HTTPException(422, "the agent id can't be changed")
    with connect() as conn:
        row = _saved(agent_id, conn, for_update=True)
        if row["edited_by"] != str(user.id) and not _previews(user):
            raise HTTPException(403, f"only {list(PREVIEW_ROLES)} can edit an agent someone else saved")
        if row["version"] != version:
            raise HTTPException(409, f"'{agent_id}' changed since version {version}; reload it")
        config = _checked(config, saved=row["config"])
        new = update_agent(config, version, edited_by=str(user.id), conn=conn)
        if new is None:
            raise HTTPException(409, f"'{agent_id}' changed since version {version}; reload it")
        _audit_agent(conn, "edit", user, config, new, saved_config=config.model_dump())
        if config.status == "published":
            _audit_agent(conn, "publish", user, config, new)
    return {"id": agent_id, "version": new, "status": config.status}


class Decision(BaseModel):
    version: int            # the version the approver reviewed
    approve: bool
    note: str = ""


@app.post("/agents/{agent_id}/approve")
def approve_agent(agent_id: str, body: Decision, user: User = Depends(current_user)) -> dict:
    """Approve or reject a safety-critical agent (company setting agent_publish)."""
    if not set(user.roles) & set(approvers_for("agent_publish")):
        raise HTTPException(403, f"only {approvers_for('agent_publish')} can approve agents")
    with connect() as conn:
        row = _saved(agent_id, conn, for_update=True)   # locked: the checks below hold until commit
        if row["version"] != body.version:
            raise HTTPException(409, f"'{agent_id}' changed since version {body.version}; review it again")
        if row["config"].status != "awaiting_approval":
            raise HTTPException(409, f"agent is {row['config'].status}, not awaiting approval")
        if row["edited_by"] == str(user.id):
            raise HTTPException(403, "nobody approves their own change")
        config = row["config"].model_copy(update={"status": "published" if body.approve else "draft"})
        new = update_agent(config, body.version, conn=conn)
        if new is None:
            raise HTTPException(409, f"'{agent_id}' changed since version {body.version}; review it again")
        _audit_agent(conn, "approve" if body.approve else "reject", user, config, new,
                     reviewed_version=body.version, note=body.note)
        if body.approve:
            _audit_agent(conn, "publish", user, config, new)
    return {"id": agent_id, "version": new, "status": config.status}


# --- audit ---

@app.get("/audit")
def audit(run_id: str | None = None, action: str | None = None,
          user: User = Depends(require_roles(*SUPERVISORS))) -> list[dict]:
    return read_audit(run_id, action)


@app.get("/approval-policies")
def approval_policies(user: User = Depends(current_user)) -> dict:
    """Who approves what, from the company role settings (e.g. for the builder's publish flow)."""
    return load_role_settings().model_dump()


@app.get("/audit/verify")
def audit_verify(user: User = Depends(require_roles("admin"))) -> dict:
    ok, msg = verify_chain()
    return {"ok": ok, "message": msg}


# --- M0 smoke test ---

@app.post("/stub/run/{config_id}")
def stub_run(config_id: str, user: User = Depends(current_user)) -> dict:
    """Validate a config from configs/ and run it on stub blocks. Never a saved agent."""
    config = hand_written(config_id)
    if config is None:
        raise HTTPException(404, f"no config '{config_id}'")
    errors = validate_config(config)
    if errors:
        raise HTTPException(422, {"errors": errors})
    run = run_stub(config)
    return {"config_id": config.id, "finished": run.finished, "error": run.error, "trace": run.trace}
