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
    # Key order matters: the model writes the keys in this order. With cannot_build first,
    # small models started by explaining why they couldn't build, then gave up (Kaggle runs,
    # 2026-12-17). Questions come first, then the draft, and cannot_build last.
    props: dict = {}
    if questions_left > 0:
        props["questions"] = {"type": "array", "maxItems": questions_left, "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "text"],
            "properties": {"id": STEP_ID, "text": {"type": "string", "minLength": 5}}}}
    props["agent"] = {"anyOf": [draft, {"type": "null"}]}
    props["cannot_build"] = {"type": ["string", "null"]}
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


EXAMPLE_CONFIG = ROOT / "configs" / "ese_entry_m1.yaml"   # hand-written and reviewed; passes validate_config


def worked_example() -> str:
    """The reviewed enclosed space entry agent as compact JSON, in the same shape as a draft.
    On the Kaggle runs both models drafted enclosed space agents but could not wire the permit
    rule checks and escalation from the rules alone; a complete example fixes the pattern."""
    cfg = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    return json.dumps({k: cfg[k] for k in ("name", "roles_allowed", "knowledge_tags", "steps")},
                      separators=(",", ":"))


def _tidy(draft: dict) -> dict:
    """Plumbing only: a 'next' or 'on_timeout' written as the text "null" means no next step.
    Nothing here touches safety settings; validate_config still checks the result."""
    def none_if_null(v):
        return None if isinstance(v, str) and v.strip().lower() in ("null", "none", "") else v
    for step in draft.get("steps") or []:
        if isinstance(step, dict):
            step["next"] = none_if_null(step.get("next"))
            if isinstance(step.get("wait"), dict):
                step["wait"]["on_timeout"] = none_if_null(step["wait"].get("on_timeout"))
    return draft


def _policy_notes() -> dict[str, str]:
    """What each approval policy needs from the other steps, so the model gets it right the
    first time instead of learning it from a failed draft."""
    notes = {}
    for pid, p in load_role_settings().approvals.items():
        text = p.description
        if p.by_space_type:
            text += (" Needs space_type_from: the id of an earlier ask_inputs step with a choice field "
                     f"named space_type (choices: {', '.join(p.by_space_type)}).")
        if p.validity_rule_set:
            text += (f" Needs a rule_check with rule set '{p.validity_rule_set}' before this approval, "
                     f"and a second rule_check with rule set '{p.validity_rule_set}' and permit_from set "
                     "to this approval step's id during the work.")
        notes[pid] = text
    return notes


def build_prompt(request: str, answers: dict[str, str], questions_left: int,
                 rule_sets: list, tags: list[str]) -> str:
    blocks = [{"type": b.type, "description": b.description, "safety_critical": b.safety_critical}
              for b in list_blocks()]
    sets = [{"id": r.id, "description": r.description, "inputs": r.inputs} for r in rule_sets]
    policies = _policy_notes()
    ask = (f"If something essential is unclear, you may ask up to {questions_left} short clarifying "
           "questions instead of drafting, each with a short snake_case id that names what it asks. "
           "Ask only when you cannot draft a sensible agent without the answer. Details the person "
           "running the agent can enter (space name, space type, readings, names) are not questions "
           "for now: collect them in an ask_inputs step."
           if questions_left else
           "Do not ask questions: draft the agent now, choosing sensible defaults for anything unclear.")
    return "\n\n".join([
        "You design agents for ship crews by combining existing blocks. Reply with JSON only.",
        "Rules:\n"
        "- Use only the blocks, rule-set ids, document tags and approval policies listed below.\n"
        "- Never write a safety limit or threshold number anywhere. Limits come only from approved "
        "rule sets, which a rule_check step references by id.\n"
        "- Step ids are unique snake_case. 'next' is a step id, null for the last step, or "
        "{\"pass\": id, \"fail\": id} after rule_check, checklist, quiz and approval steps.\n"
        "- Steps with an approval block wait for the event 'approval'.\n"
        "- All blocks below are available. Which block for what: values from the user (including gas "
        "readings and the space type) -> ask_inputs; checking readings -> rule_check; tick-off lists "
        "and inspection rounds -> checklist; training and tests -> quiz; answering from ship "
        "documents -> search_docs; sign-off -> approval; alerting people -> escalate; "
        "records and reports -> template.\n"
        "- Missing details are never a reason to refuse: ask a question, or choose a sensible default "
        "and draft.\n"
        "- Set cannot_build (one plain sentence, with agent null) only when the main job needs something "
        "no block can do, such as ordering from suppliers, sending email, or reading sensors or "
        "controlling machinery. Otherwise leave cannot_build null.",
        ask,
        "Blocks:\n" + json.dumps(blocks, indent=1),
        "Rule sets:\n" + json.dumps(sets, indent=1),
        "Approval policies:\n" + json.dumps(policies, indent=1),
        "Document tags: " + ", ".join(tags),
        "Worked example: a complete, reviewed enclosed space entry agent. When a request needs gas "
        "readings, permits, approvals or escalation, follow its pattern (readings -> rule_check -> "
        "escalate on fail; the permit rule_check before entry and the one during the work; 'next' ids that "
        "exist) and adapt the steps to the request. Use only the parts a request needs:\n"
        + worked_example(),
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
    for step in steps:               # a source on a checklist item is looked up, never written by a model
        items = step.get("settings", {}).get("items") if step.get("block") == "checklist" else None
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                item.pop("citation", None)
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


# Jobs our blocks do. A first-try refusal that names one of these is usually the model
# missing the block (7B refused "galley hygiene checklist" 3/3 on Kaggle, 2026-12-18).
BLOCK_JOBS = re.compile(r"checklist|\bcheck|inspect|\bround|quiz|\btrain|approv|sign.?off|escalat|alert|"
                        r"record|report|template|search|document|question", re.I)


def _second_look(reason: str) -> str:
    return (f"\n\nYou said you can't build this: \"{reason}\" But that job is covered: tick-off lists, "
            "checks and inspections -> checklist; training -> quiz; alerting people -> escalate; "
            "records and reports -> template; answering from documents -> search_docs. Send a draft "
            "agent using these blocks. Set cannot_build again only if the main job still needs "
            "something no block can do.")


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

    config, errors, second_look = None, [], ""
    for attempt in range(max_retries + 1):
        feedback = ("\n\nYour last draft was invalid. Fix these errors and send the whole draft again "
                    "(cannot_build is not an option now):\n"
                    + "\n".join(f"- {e}" for e in errors)) if errors else second_look
        try:
            reply = provider.complete_json(prompt + feedback, schema)
        except LLMError as exc:
            return BuildResult(config=None, questions=[], errors=[f"The builder needs the local model: {exc}"])

        if reply.get("cannot_build"):
            reason = str(reply["cannot_build"])
            if attempt == 0 and BLOCK_JOBS.search(reason):
                second_look = _second_look(reason)       # ask once more; a second refusal stands
                continue
            if attempt == 0 or (second_look and not errors):
                return BuildResult(config=None, questions=[],
                                   errors=[f"I can't build this yet: {reason}"])
            # It already judged the request buildable; giving up on a correction would hide a
            # fixable draft as "can't build" (14B did this on the Kaggle runs). Count it as a failed try.
            errors = errors or ["agent: send the corrected draft"]
            continue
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
            config = assemble(_tidy(draft), request)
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
