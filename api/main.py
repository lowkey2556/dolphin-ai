"""Dolphin builder and run API."""

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from api.deps import current_user, require_roles
from blocks.registry import list_blocks
from builder.build import _allow_drafts, build_agent, stated_limits
from builder.generate import Job, generate_steps
from blocks.validate import validate_config
from contracts.models import AgentConfig, AuditEvent, BlockSpec, BuildResult, RuleSetSpec, SearchResult
from runtime.runner import GraphRuntime
from records.agents import create_agent, get_agent, list_agents, update_agent
from records.audit import append_audit, read_audit, verify_chain, write_audit
from records.approval_log import ACTIONS as APPROVAL_ACTIONS, Origin, append_approval, read_approval_log
from records.auth import AuthError, User, authenticate, create_token, find_user, set_roles
from records.db import connect
from records.second_factor import (Proof, SecondFactorError, check_pin_format, clear_pin, is_senior, set_pin,
                                   verify as verify_second_factor)
from rules.registry import list_rule_sets
from rules.roles import approvers_for, load_role_settings, publish_needs_approval
from stubs.runner import run_stub

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
SUPERVISORS = ("officer", "master", "admin")
PREVIEW_ROLES = ("builder", "officer", "master", "admin")   # may run draft configs and edit any agent
LOG_READERS = ("master", "admin")                          # may read the approval log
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


# --- second factor (PIN) for senior roles ---

def _origin(request: Request) -> Origin:
    h = request.headers
    return Origin(ip=request.client.host if request.client else None, forwarded_for=h.get("x-forwarded-for"),
                  device_id=h.get("x-device-id"), user_agent=h.get("user-agent"))


def _confirm(user: User, pin: str | None) -> tuple[User, str]:
    """Senior roles confirm with their PIN. Returns the user as the database has them now, and the method used.

    Roles must still match the token: a role removed since login can't be used.
    """
    if not is_senior(user.roles):
        return user, "none"
    proof = Proof(method="pin", value=pin) if pin else None
    try:
        fresh = verify_second_factor(user, proof)
    except SecondFactorError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    if sorted(fresh.roles) != sorted(user.roles):
        raise HTTPException(403, "your roles have changed since you logged in; log in again")
    return fresh, proof.method


class SetPin(BaseModel):
    password: str           # re-enter the password to set or change the PIN
    pin: str


@app.put("/auth/pin")
def set_own_pin(body: SetPin, request: Request, user: User = Depends(current_user)) -> dict:
    """Set or change your own PIN (4 to 8 digits). Needed by officers, masters and admins."""
    try:
        authenticate(user.username, body.password)
    except AuthError as exc:
        raise HTTPException(403, "wrong password") from exc
    try:
        check_pin_format(body.pin)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with connect() as conn:
        set_pin(user.id, body.pin, conn)
        append_audit(conn, AuditEvent(action="pin_set", user_id=str(user.id), agent_id="-", step="pin_set",
                                      payload={"username": user.username, **_origin(request).model_dump()},
                                      at=datetime.now(timezone.utc)))
    return {"ok": True}


# --- users: role changes (admin, with PIN) ---

class RoleChange(BaseModel):
    roles: list[str]
    pin: str | None = None
    reason: str = ""


@app.put("/users/{username}/roles")
def change_roles(username: str, body: RoleChange, request: Request,
                 user: User = Depends(require_roles("admin"))) -> dict:
    """Replace a user's roles. Takes effect at their next login."""
    if username == user.username:
        raise HTTPException(403, "nobody changes their own roles")
    user, factor = _confirm(user, body.pin)
    with connect() as conn:
        try:
            changed = set_roles(conn, username, body.roles)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if changed is None:
            raise HTTPException(404, f"no user '{username}'")
        target, before = changed
        detail = {"before": before, "after": body.roles, "reason": body.reason}
        append_approval(conn, "role_change", username, user, factor, _origin(request), detail)
        append_audit(conn, AuditEvent(action="role_change", user_id=str(user.id), agent_id="-",
                                      step="role_change", payload={"username": username, **detail},
                                      at=datetime.now(timezone.utc)))
    return {"username": username, "roles": target.roles}


class PinReset(BaseModel):
    pin: str | None = None      # the admin's own PIN
    reason: str = ""


@app.post("/users/{username}/pin/reset")
def reset_pin(username: str, body: PinReset, request: Request,
              user: User = Depends(require_roles("admin"))) -> dict:
    """Clear someone's forgotten or locked PIN; they set a new one with PUT /auth/pin."""
    user, factor = _confirm(user, body.pin)
    with connect() as conn:
        target = find_user(conn, username)
        if target is None:
            raise HTTPException(404, f"no user '{username}'")
        clear_pin(target.id, conn)
        append_approval(conn, "pin_reset", username, user, factor, _origin(request), {"reason": body.reason})
    return {"username": username, "pin": "cleared"}


# --- search ---

@app.get("/search", response_model=list[SearchResult])
def search_docs(q: str, tags: list[str] = Query(default=[]), prefer: list[str] = Query(default=[]),
                k: int = Query(default=5, ge=1, le=10), user: User = Depends(current_user)) -> list[SearchResult]:
    """`tags` keeps to documents with these tags; `prefer` leaves them only for a clearly better match."""
    from knowledge.search import search, search_preferring
    return search_preferring(q, prefer, k) if prefer and not tags else search(q, tags, k)


# --- documents (the approved PDFs the answers quote) ---

DOCS_DIR = Path(os.environ.get("DOLPHIN_DOCS_DIR") or Path(__file__).resolve().parents[1] / "docs" / "samples")


@app.get("/documents")
def list_documents(tags: list[str] = Query(default=[]), user: User = Depends(current_user)) -> list[dict]:
    """Documents that carry any of these tags (all documents when no tag is given)."""
    with connect() as conn:
        rows = conn.execute("SELECT doc_id, title, revision, tags FROM documents"
                            " WHERE cardinality(%s::text[]) = 0 OR tags && %s::text[] ORDER BY doc_id",
                            (tags, tags)).fetchall()
    return [{"doc_id": r["doc_id"], "title": r["title"], "revision": r["revision"], "tags": list(r["tags"])} for r in rows]


@app.get("/documents/{doc_id}/pdf")
def document_pdf(doc_id: str, user: User = Depends(current_user)) -> FileResponse:
    with connect() as conn:
        row = conn.execute("SELECT source_path FROM documents WHERE doc_id = %s", (doc_id,)).fetchone()
    path = DOCS_DIR / Path(row["source_path"]).name if row else None   # file name only: never a path from outside the folder
    if not path or not path.is_file():
        raise HTTPException(404, "document not found")
    return FileResponse(path, media_type="application/pdf", filename=path.name, content_disposition_type="inline")


# --- runs ---

class StartRun(BaseModel):
    config_id: str


@app.post("/runs")
def start_run(body: StartRun, user: User = Depends(current_user)) -> dict:
    config = load_config(body.config_id)
    errors = validate_config(config)
    if errors:
        raise HTTPException(422, {"errors": errors})
    # admin may run any agent (to test and support it); approvals inside the run still need the right role and PIN
    if "admin" not in user.roles and not set(user.roles) & set(config.roles_allowed):
        raise HTTPException(403, "This agent is for " + ", ".join(r.replace("_", " ") for r in config.roles_allowed) + " only.")
    if config.status != "published" and not _previews(user):
        raise HTTPException(403, f"agent is {config.status}; crew can only run published agents")
    # roles.yaml agent_publish: the master approves a safety-critical agent before anyone uses it.
    # Previews of unpublished agents are for low-risk saved agents and the hand-written configs only.
    if (config.status != "published" and config.risk_tier == "safety_critical"
            and hand_written(body.config_id) is None):
        raise HTTPException(403, f"agent is {config.status}; a safety-critical agent can't be run "
                                 f"until {approvers_for('agent_publish')} approve it")
    return _view(runtime.start(config, user_id=str(user.id), user_roles=user.roles), user)


def _view(run, user: User) -> dict:
    """The run as the app shows it; "yours" says whether this user is the one running it."""
    return {**run.view(), "agent_name": run.config.name, "yours": run.user_id == str(user.id)}


def _get_run(run_id: str):
    run = runtime.get(run_id)
    if run is None:
        raise HTTPException(404, "no such run")
    return run


@app.get("/runs/{run_id}")
def get_run(run_id: str, user: User = Depends(current_user)) -> dict:
    run = _get_run(run_id)
    if run.user_id != str(user.id) and not set(user.roles) & set(SUPERVISORS) and not _waits_on(run, user):
        raise HTTPException(403, "not your run")
    return _view(run, user)


@app.get("/runs/{run_id}/procedure", response_model=list[SearchResult])
def run_procedure(run_id: str, user: User = Depends(current_user)) -> list[SearchResult]:
    """What the approved documents say to do about the alert this run is waiting on.
    Asked for after the alert has gone out, so a slow search never delays the alert."""
    get_run(run_id, user)      # same access rule as the run itself
    run = _get_run(run_id)
    step = next((s for s in run.config.steps if s.id == run.current), None)
    if step is None or step.block != "escalate" or not step.settings.get("procedure"):
        return []
    return runtime.blocks["recover"].lookup(step.settings["procedure"])


def _waits_on(run, user: User) -> bool:
    """True if this paused run needs a decision from this user (not the person running it)."""
    if run.user_id == str(user.id) or run.current is None:
        return False
    step = next((s for s in run.config.steps if s.id == run.current), None)
    if step is None:
        return False
    if run.status == "waiting_input" and step.block == "approval":
        return bool(set(user.roles) & set(run.prompt.get("approver_roles", [])))
    if run.status == "waiting_event" and step.wait and step.wait.for_event == "escalation_ack":
        return bool(set(user.roles) & (set(step.settings.get("to_roles", [])) | set(SUPERVISORS)))
    return False


@app.get("/runs")
def list_runs(user: User = Depends(current_user)) -> dict:
    """My recent runs, and runs paused for my decision (permits to approve, alerts to acknowledge)."""
    from runtime.runner import snapshot
    with connect() as conn:
        rows = conn.execute(
            "SELECT r.state, (SELECT min(a.at) FROM audit_log a WHERE a.run_id = r.run_id) AS started_at,"
            " u.username AS owner FROM run_checkpoints r"
            " LEFT JOIN users u ON u.id::text = r.state->>'user_id'"
            " ORDER BY started_at DESC NULLS LAST LIMIT 500").fetchall()
    mine, for_me = [], []
    for row in rows:
        run = snapshot.validate_python(row["state"])
        item = {"run_id": run.run_id, "agent_id": run.config.id, "agent_name": run.config.name,
                "status": run.status, "current_step": run.current, "message": run.message,
                "owner": row["owner"], "started_at": row["started_at"]}
        if run.user_id == str(user.id) and len(mine) < 30:
            mine.append(item)
        elif _waits_on(run, user):
            for_me.append(item)
    return {"mine": mine, "for_me": for_me}


@app.post("/runs/{run_id}/events")
def send_event(run_id: str, event: dict, request: Request, user: User = Depends(current_user)) -> dict:
    pin = event.pop("pin", None)          # never stored: not in the run, the audit or the log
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
    # Acknowledging an escalation and deciding a permit are confirmed decisions:
    # senior roles enter their PIN, and each one goes in the approval log.
    if run.status == "waiting_event" and step.wait and step.wait.for_event == "escalation_ack" \
            and event.get("ack") is True and not event.get("timeout"):
        decision = "escalation_ack"
    elif run.status == "waiting_input" and step.block == "approval" and "decision" in event:
        decision = "permit"
    else:
        decision = None
    factor = "none"
    if decision:
        user, factor = _confirm(user, pin)
    # "by" always comes from the token; a client-supplied "by" is overwritten.
    event = {**event, "by": {"user_id": str(user.id), "username": user.username, "roles": user.roles}}
    seen = len(run.history)
    origin = _origin(request)

    def log(conn, after) -> None:
        detail = {"agent_id": run.config.id, "step": step.id}
        if decision == "escalation_ack":
            alert = (run.outputs.get(step.id) or {}).get("alert", {})
            append_approval(conn, "escalation_ack", run.run_id, user, factor, origin,
                            {**detail, "message": alert.get("message"), "to_roles": alert.get("to_roles")})
        elif decision == "permit":
            for entry in after.history[seen:]:
                if entry["step"] == step.id and entry["outcome"] in ("pass", "fail"):
                    out = after.outputs.get(step.id, {})
                    append_approval(conn, "permit_approve" if out.get("approved") else "permit_reject",
                                    run.run_id, user, factor, origin,
                                    {**detail, "subject": out.get("subject"), "comment": out.get("comment", "")})
    try:
        return _view(runtime.send(run, event, also=log if decision else None), user)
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


@app.post("/agents/{agent_id}/generate")
def generate_agent_steps(agent_id: str, user: User = Depends(current_user)) -> dict:
    """Write a saved agent's steps again from its purpose and the procedures on board.
    Nothing is saved: the person reviews the draft and saves it as an ordinary edit."""
    row = _saved(agent_id)
    if row["edited_by"] != str(user.id) and not _previews(user):
        raise HTTPException(403, f"only {list(PREVIEW_ROLES)} can edit an agent someone else saved")
    saved = row["config"]
    result = generate_steps(Job(id=saved.id, name=saved.name, request=saved.purpose, roles_allowed=saved.roles_allowed))
    write_audit(AuditEvent(
        action="build", user_id=str(user.id), agent_id=saved.id, step="generate",
        payload={"request": saved.purpose, "from_version": row["version"], "errors": result.errors,
                 "steps": [s.id for s in result.config.steps] if result.config else []},
        at=datetime.now(timezone.utc)))
    return {"config": result.config, "errors": result.errors, "notes": result.notes}


class Decision(BaseModel):
    version: int            # the version the approver reviewed
    approve: bool
    note: str = ""
    pin: str | None = None  # senior roles confirm with their PIN


@app.post("/agents/{agent_id}/approve")
def approve_agent(agent_id: str, body: Decision, request: Request, user: User = Depends(current_user)) -> dict:
    """Approve or reject a safety-critical agent (company setting agent_publish)."""
    if not set(user.roles) & set(approvers_for("agent_publish")):
        raise HTTPException(403, f"only {approvers_for('agent_publish')} can approve agents")
    user, factor = _confirm(user, body.pin)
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
        append_approval(conn, "agent_approve" if body.approve else "agent_reject", agent_id, user, factor,
                        _origin(request), {"reviewed_version": body.version, "new_version": new,
                                           "risk_tier": config.risk_tier, "note": body.note})
        if body.approve:
            _audit_agent(conn, "publish", user, config, new)
    return {"id": agent_id, "version": new, "status": config.status}


# --- audit ---

@app.get("/audit")
def audit(run_id: str | None = None, action: str | None = None,
          user: User = Depends(require_roles(*SUPERVISORS))) -> list[dict]:
    return read_audit(run_id, action)


@app.get("/approval-log")
def approval_log(action: str | None = None, target: str | None = None, username: str | None = None,
                 limit: int = Query(default=200, ge=1, le=1000),
                 user: User = Depends(require_roles(*LOG_READERS))) -> list[dict]:
    """Approvals, rejections, escalation acknowledgements and role changes, newest first."""
    if action is not None and action not in APPROVAL_ACTIONS:
        raise HTTPException(422, f"action is one of {list(APPROVAL_ACTIONS)}")
    return read_approval_log(action, target, username, limit)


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
