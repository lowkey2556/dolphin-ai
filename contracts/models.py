"""Shared data models, copied from docs/build-plan.md "Day-one contracts".

Do not change these without a pull request that both Person A and Person B
review. Changes agreed since day one are listed in docs/contracts-notes.md.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# --- What the builder can choose from (Person A publishes, Person B reads) ---
class BlockSpec(BaseModel):
    type: str               # "ask_inputs", "search_docs", "rule_check", "checklist",
                            # "quiz", "approval", "escalate", "recover", "template"
    description: str        # plain words the builder model reads
    settings_schema: dict   # JSON Schema for this block's settings
    safety_critical: bool   # using it raises the agent's risk tier


class RuleSetSpec(BaseModel):
    id: str                 # e.g. "ese_atmosphere_v1"
    description: str
    inputs: list[str]       # e.g. ["O2", "CO2", "LFL", "H2S", "CO"]
    status: Literal["draft", "approved"]   # the builder refuses drafts outside tests
    approved_by: str | None                # None while status is "draft"
    version: str            # thresholds live in the file, never in a config


# --- What the builder produces (Person B writes, runtime runs) ---
class Wait(BaseModel):
    for_event: Literal["approval", "escalation_ack", "timer"]
    timeout_min: int | None = None   # e.g. re-test interval or officer response time
    on_timeout: str | None = None    # step to go to if nothing arrives


class Step(BaseModel):
    id: str
    block: str              # must match a BlockSpec.type
    settings: dict          # must pass that block's settings_schema
    next: str | dict[Literal["pass", "fail"], str] | None  # next step id, or {"pass": id, "fail": id};
                            # may point back to an earlier step (a loop,
                            # e.g. gas re-test during entry)
    wait: Wait | None = None  # pause here until the event; state is saved
                              # in the run_checkpoints table, so a wait
                              # survives a restart


class AgentConfig(BaseModel):   # saved as YAML
    schema_version: str = "1.0" # format version, so older saved agents still load
    id: str
    name: str
    purpose: str            # the user's request, kept as written
    roles_allowed: list[str]
    knowledge_tags: list[str]
    rule_sets: list[str]    # must match RuleSetSpec.id; never raw numbers
    risk_tier: Literal["low", "safety_critical"]
    status: Literal["draft", "awaiting_approval", "published"]
    steps: list[Step]


class Question(BaseModel):
    id: str                 # stable across retries; answers are keyed by it
    text: str


class BuildResult(BaseModel):
    config: AgentConfig | None
    questions: list[Question]  # clarifying questions for the user
    errors: list[str]       # schema or registry errors still open


# --- What blocks return at run time ---
class Citation(BaseModel):
    doc_id: str
    section: str
    page: int | None
    quote: str


class SearchResult(BaseModel):
    text: str
    score: float
    citation: Citation


class RuleCheckResult(BaseModel):
    rule_id: str
    status: Literal["pass", "fail", "missing", "not_configured"]
                            # missing: no usable reading (absent, non-numeric or negative);
                            # not_configured: the rule set has no limit for it yet
    passed: bool            # kept for compatibility: True only when status is "pass"
    message: str
    threshold_source: str   # rule-set version + the source of this value:
                            # an MSC.581(110) clause, or a named exposure-limit
                            # source for toxic gases

    @model_validator(mode="after")
    def _passed_matches_status(self):
        if self.passed != (self.status == "pass"):
            raise ValueError("passed must be True exactly when status is 'pass'")
        return self


class AuditEvent(BaseModel):
    action: Literal["build", "edit", "approve", "reject", "publish", "run_step", "login",
                    "pin_set", "role_change"]
    run_id: str | None = None   # None for builds, edits, approvals and logins
    user_id: str
    agent_id: str
    step: str
    payload: dict
    at: datetime            # must be timezone-aware (stored as UTC)

    @field_validator("at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("at must be timezone-aware, e.g. datetime.now(timezone.utc)")
        return v


# --- The one interface every block implements (Person A), called by the runtime (Person B) ---
class RunState(BaseModel):
    """What the runtime gives a block. The runtime owns it; a block only reads it."""
    run_id: str
    agent_id: str
    user_id: str
    user_roles: list[str] = Field(default_factory=list)
    step_id: str                                  # the step being run now
    outputs: dict[str, dict[str, Any]] = Field(default_factory=dict)  # latest output per step id
    event: dict[str, Any] | None = None           # what the user or an event supplied for this step:
                                                  # input values, ticked items, quiz answers,
                                                  # an approval decision, a question
    prompt: dict[str, Any] = Field(default_factory=dict)  # what this step showed while it waited


class BlockOutcome(BaseModel):
    outcome: Literal["pass", "fail", "done", "waiting"]
    # pass/fail: follow next["pass"/"fail"]; done: follow next (or "pass");
    # waiting: this step needs input or an event before it can finish
    output: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)
    message: str = ""
