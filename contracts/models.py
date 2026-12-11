"""Shared data models, copied from docs/build-plan.md "Day-one contracts".

Do not change these without a pull request that both Person A and Person B
review. Proposed changes are listed in docs/contracts-notes.md.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


# --- What the builder can choose from (Person A publishes, Person B reads) ---
class BlockSpec(BaseModel):
    type: str               # "ask_inputs", "search_docs", "rule_check", "checklist",
                            # "quiz", "approval", "escalate", "template"
    description: str        # plain words the builder model reads
    settings_schema: dict   # JSON Schema for this block's settings
    safety_critical: bool   # using it raises the agent's risk tier


class RuleSetSpec(BaseModel):
    id: str                 # e.g. "ese_atmosphere_v1"
    description: str
    inputs: list[str]       # e.g. ["O2", "CO2", "LFL", "H2S", "CO"]
    approved_by: str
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
    next: str | dict | None # next step id, or {"pass": id, "fail": id};
                            # may point back to an earlier step (a loop,
                            # e.g. gas re-test during entry)
    wait: Wait | None = None  # pause here until the event; state is saved
                              # by the LangGraph checkpointer, so a wait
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


class BuildResult(BaseModel):
    config: AgentConfig | None
    questions: list[str]    # clarifying questions for the user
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
    passed: bool
    message: str
    threshold_source: str   # rule-set version + the source of this value:
                            # an MSC.581(110) clause, or a named exposure-limit
                            # source for toxic gases


class AuditEvent(BaseModel):
    run_id: str
    user_id: str
    agent_id: str
    step: str
    payload: dict
    at: datetime
