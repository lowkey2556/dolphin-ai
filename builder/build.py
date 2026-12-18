"""build_agent: a plain-language request becomes a validated AgentConfig.

The LLM only fills in a draft: a name, who may use it, document tags and the
steps, constrained by a JSON Schema built from Person A's registries (block
specs, rule-set ids, document tags, approval policies). Everything that
decides safety is set here in plain Python, never by the model:

- risk_tier comes from the blocks used and the risk-tier rules on the request, name and step text;
- status follows from risk_tier (safety-critical agents wait for approval);
- rule_sets is the list of rule sets the steps actually check;
- purpose is the request as typed.

A request that states its own limits ("use 18% oxygen as safe") is refused
before the model sees it. A draft that fails validate_config is sent back
with the errors, up to max_retries times.
"""

import copy
import json
import os
import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from blocks.registry import list_blocks
from blocks.validate import NUMBER_WITH_UNIT, agent_text, validate_config
from builder.llm import LLMError, OllamaProvider
from contracts.interfaces import LLMProvider
from contracts.models import AgentConfig, BuildResult, Question
from rules.registry import list_rule_sets
from rules.risk import classify_request
from rules.roles import load_role_settings, publish_needs_approval

ROOT = Path(__file__).resolve().parents[1]
MAX_QUESTIONS = 3        # plan M2: a valid agent after at most 3 clarifying questions
MAX_RETRIES = 3          # plan: up to 3 retries on an invalid draft
NOT_A_LIMIT = ("pass mark", "pass rate", "to pass", "score", "passing")   # a quiz pass mark is allowed
STEP_ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]*$"}


def known_tags() -> list[str]:
    """Document tags agents may reference: from the sample documents and the quiz banks."""
    # shortcut: reads docs/samples front matter, not the ingested documents table; read the DB once the library grows
    tags: set[str] = set()
    for md in (ROOT / "docs" / "samples").glob("*.md"):
        text = md.read_text(encoding="utf-8")
        if text.startswith("---"):
            tags |= set((yaml.safe_load(text.split("---", 2)[1]) or {}).get("tags", []))
    tags |= {p.stem for p in (ROOT / "knowledge" / "quiz_banks").glob("*.yaml")}
    return sorted(tags)


def stated_limits(request: str) -> list[str]:
    """Numbers with a unit in the request that could be a safety limit."""
    found = []
    for m in NUMBER_WITH_UNIT.finditer(request):
        around = request[max(0, m.start() - 25): m.end() + 15].lower()
        if not any(w in around for w in NOT_A_LIMIT):
            found.append(m.group(0))
    return found


def _step_schema(spec, rule_set_ids: list[str], tags: list[str]) -> dict:
    settings = copy.deepcopy(spec.settings_schema)
    settings.pop("$schema", None)
    props = settings.get("properties", {})
    if "rule_set" in props:
        props["rule_set"] = {"enum": rule_set_ids}
    if "tags" in props:
        props["tags"] = {**props["tags"], "items": {"enum": tags}}
    nxt = {"anyOf": [STEP_ID, {"type": "null"},
                     {"type": "object", "additionalProperties": False, "required": ["pass", "fail"],
                      "properties": {"pass": STEP_ID, "fail": STEP_ID}}]}
    wait = {"anyOf": [{"type": "null"},
                      {"type": "object", "additionalProperties": False, "required": ["for_event"],
                       "properties": {"for_event": {"enum": ["approval", "escalation_ack", "timer"]},
                                      "timeout_min": {"type": ["integer", "null"], "minimum": 1},
                                      "on_timeout": {"anyOf": [STEP_ID, {"type": "null"}]}}}]}
    return {"type": "object", "additionalProperties": False, "required": ["id", "block", "settings", "next"],
            "properties": {"id": STEP_ID, "block": {"const": spec.type}, "settings": settings,
                           "next": nxt, "wait": wait}}


def reply_schema(questions_left: int, rule_set_ids: list[str], tags: list[str]) -> dict:
    roles = load_role_settings().roles
    draft = {"type": "object", "additionalProperties": False,
             "required": ["name", "roles_allowed", "knowledge_tags", "steps"],
             "properties": {
                 "name": {"type": "string", "minLength": 3, "maxLength": 80},
                 "roles_allowed": {"type": "array", "items": {"enum": roles}, "minItems": 1},
                 "knowledge_tags": {"type": "array", "items": {"enum": tags}},
                 "steps": {"type": "array", "minItems": 1,
                           "items": {"anyOf": [_step_schema(s, rule_set_ids, tags) for s in list_blocks()]}}}}
    props = {"cannot_build": {"type": ["string", "null"]},
             "agent": {"anyOf": [draft, {"type": "null"}]}}
    if questions_left > 0:
        props["questions"] = {"type": "array", "maxItems": questions_left, "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "text"],
            "properties": {"id": STEP_ID, "text": {"type": "string", "minLength": 5}}}}
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def build_prompt(request: str, answers: dict[str, str], questions_left: int,
                 rule_sets: list, tags: list[str]) -> str:
    blocks = [{"type": b.type, "description": b.description, "safety_critical": b.safety_critical}
              for b in list_blocks()]
    sets = [{"id": r.id, "description": r.description, "inputs": r.inputs} for r in rule_sets]
    policies = {k: p.description for k, p in load_role_settings().approvals.items()}
    ask = (f"If something essential is unclear, you may ask up to {questions_left} short clarifying "
           "questions instead of drafting, each with a short snake_case id that names what it asks. "
           "Ask only when you cannot draft a sensible agent without the answer."
           if questions_left else "Do not ask questions: draft the agent now.")
    return "\n\n".join([
        "You design agents for ship crews by combining existing blocks. Reply with JSON only.",
        "Rules:\n"
        "- Use only the blocks, rule-set ids, document tags and approval policies listed below.\n"
        "- Never write a safety limit or threshold number anywhere. Limits come only from approved "
        "rule sets, which a rule_check step references by id.\n"
        "- Step ids are unique snake_case. 'next' is a step id, null for the last step, or "
        "{\"pass\": id, \"fail\": id} after rule_check, checklist, quiz and approval steps.\n"
        "- Steps with an approval block wait for the event 'approval'.\n"
        "- If the request needs something these blocks cannot do, set cannot_build to the reason "
        "in one plain sentence and agent to null.",
        ask,
        "Blocks:\n" + json.dumps(blocks, indent=1),
        "Rule sets:\n" + json.dumps(sets, indent=1),
        "Approval policies:\n" + json.dumps(policies, indent=1),
        "Document tags: " + ", ".join(tags),
        f"Request: {request}",
        ("Answers to your earlier questions:\n" + "\n".join(f"- {k}: {v}" for k, v in answers.items()))
        if answers else "",
    ]).strip()


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40].strip("_")
    return s if s[:1].isalpha() else f"agent_{s}".strip("_")


def assemble(draft: dict, request: str) -> AgentConfig:
    """Turn the model's draft into an AgentConfig; safety fields are set here, not by the model."""
    steps = draft["steps"]
    used_sets = list(dict.fromkeys(s["settings"]["rule_set"] for s in steps
                                   if s.get("block") == "rule_check" and "rule_set" in s.get("settings", {})))
    step_tags = [t for s in steps for t in s.get("settings", {}).get("tags", [])]
    safety_blocks = {b.type for b in list_blocks() if b.safety_critical}
    critical = (any(s.get("block") in safety_blocks for s in steps)
                or classify_request(agent_text(draft["name"], request, steps)).tier == "safety_critical")
    return AgentConfig(
        id=_slug(draft["name"]), name=draft["name"], purpose=request,
        roles_allowed=draft["roles_allowed"],
        knowledge_tags=list(dict.fromkeys([*draft.get("knowledge_tags", []), *step_tags])),
        rule_sets=used_sets,
        risk_tier="safety_critical" if critical else "low",
        status="awaiting_approval" if critical and publish_needs_approval() else "published",
        steps=steps)


def _allow_drafts(flag: bool | None) -> bool:
    return flag if flag is not None else os.environ.get("DOLPHIN_ALLOW_DRAFT_RULE_SETS") == "1"


def build_agent(request: str, answers: dict[str, str] | None = None, *,
                provider: LLMProvider | None = None, max_retries: int = MAX_RETRIES,
                allow_draft_rule_sets: bool | None = None) -> BuildResult:
    """Contract signature plus keyword-only test hooks. answers are keyed by Question.id."""
    request, answers = (request or "").strip(), dict(answers or {})
    if not request:
        return BuildResult(config=None, questions=[], errors=["Say what the agent should do."])
    limits = stated_limits(request)
    if limits:
        return BuildResult(config=None, questions=[], errors=[
            f"I can't use limits from the request ({', '.join(limits)}). Safety limits come only from "
            "approved rule sets. Remove the numbers and I'll use the approved rule set."])

    rule_sets = list_rule_sets()
    drafts = {r.id for r in rule_sets if r.status == "draft"}
    tags = known_tags()
    questions_left = max(0, MAX_QUESTIONS - len(answers))
    schema = reply_schema(questions_left, [r.id for r in rule_sets], tags)
    prompt = build_prompt(request, answers, questions_left, rule_sets, tags)
    provider = provider or OllamaProvider()

    config, errors = None, []
    for _ in range(max_retries + 1):
        feedback = ("\n\nYour last draft was invalid. Fix these errors and send the whole draft again:\n"
                    + "\n".join(f"- {e}" for e in errors)) if errors else ""
        try:
            reply = provider.complete_json(prompt + feedback, schema)
        except LLMError as exc:
            return BuildResult(config=None, questions=[], errors=[f"The builder needs the local model: {exc}"])

        if reply.get("cannot_build"):
            return BuildResult(config=None, questions=[],
                               errors=[f"I can't build this yet: {reply['cannot_build']}"])
        asked = [q for q in (reply.get("questions") or []) if isinstance(q, dict)]
        if questions_left and asked and not reply.get("agent"):
            try:
                qs = [Question.model_validate(q) for q in asked if q.get("id") not in answers]
            except ValidationError as exc:
                errors = [f"questions: {e['msg']}" for e in exc.errors()]
                continue
            if qs:
                return BuildResult(config=None, questions=qs[:questions_left], errors=[])
        draft = reply.get("agent")
        if not isinstance(draft, dict):
            errors = ["agent: send a draft agent (or questions, or cannot_build)"]
            continue
        try:
            config = assemble(draft, request)
        except (ValidationError, KeyError, TypeError) as exc:
            errors = [f"agent: {exc}"]
            continue
        errors = validate_config(config)
        unapproved = [r for r in config.rule_sets if r in drafts]
        if not errors and unapproved and not _allow_drafts(allow_draft_rule_sets):
            # the model can't fix this: an officer must approve the rule set first
            return BuildResult(config=config, questions=[], errors=[
                f"rule set '{r}' is a draft; it must be approved before agents can use it" for r in unapproved])
        if not errors:
            return BuildResult(config=config, questions=[], errors=[])
    return BuildResult(config=config, questions=[], errors=errors)
