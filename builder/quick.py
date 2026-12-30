"""quick_build: a small model (2B to 4B) drafts simple agents in a minute or two on a laptop.

builder.build asks the model for every step, which needs a bigger model or a GPU. Here the
model answers three small questions: what kind of job it is, a title, and what to tick off.
Plain Python builds the steps from a fixed pattern, so a wrong answer can't break the wiring.

The model never writes a dangerous job. In tests (2026-12-29) one small model turned tank entry
into a plain checklist and another made up gas limits. So the risk rules read the request first:

- entering a space or testing its air -> a copy of the reviewed entry agent, no model involved;
- other dangerous work (hot work, isolation, height) -> refused, there is no reviewed agent yet;
- a checklist item that names a limit or a dangerous activity is dropped.

When an approved manual covers the job, the items are lines of that manual, word for word, with
the page. The model only picks which lines belong. Items it writes itself fill in for the rest.
If the request asks to alert an officer, the pattern gets a real alert step.
"""

import hashlib
import logging
import os
import re
from collections.abc import Callable

import yaml

from blocks.validate import validate_config
from builder.build import EXAMPLE_CONFIG, _allow_drafts, _slug, assemble, known_tags, stated_limits
from builder.llm import LLMError, OllamaProvider
from contracts.interfaces import LLMProvider
from contracts.models import AgentConfig, BuildResult, Citation, SearchResult
from rules.registry import list_rule_sets
from rules.risk import classify_request

log = logging.getLogger(__name__)

# Apache 2.0. It named the right kind of job for 10 of 10 test requests, granite4:3b for 8 of 10
# (2026-12-29). qwen2.5:3b is licensed for research only.
DEFAULT_MODEL = "qwen3.5:2b"
ENTRY = {"enclosed_space_entry", "atmosphere_testing"}
EVERYONE = ["crew", "officer", "chief_officer", "chief_engineer", "master"]
MIN_ITEMS, MAX_ITEMS, ITEM_CHARS = 3, 7, 140
KINDS = ["checklist", "training", "tank_entry", "ask_manuals", "not_possible"]
TRAINING = re.compile(r"\b(quiz\w*|train(s|ing|ees?)?|teach\w*|test (the |new |my |our )?(crew|cadets?|engineers?))\b", re.I)
LISTS = re.compile(r"check|inspect|\brounds?\b|hygiene|tick", re.I)
# "tell the officer if ...", "let the chief engineer know": the request wants a real alert.
ALERT = re.compile(r"\b(?:alert|notify|inform|tell|warn|call|escalate|refer|let|report\b[^.;]{0,40}?\bto)\b[^.;]{0,60}?"
                   r"\b(chief officer|chief engineer|master|captain|officer)\b", re.I)
ALERT_ANYONE = re.compile(r"\b(?:raise|send|give) an? (?:alert|alarm)\b", re.I)
NO_ALERT = re.compile(r"\b(?:don'?t|do not|never|without|no need to)\s+(?:\w+\s+)?"
                      r"(?:alert|notify|inform|tell|warn|call|escalat|report|refer|let|rais|send)", re.I)
# Quiz banks and the words that point to them. Questions are never written by the model.
BANKS = {"enclosed_space": re.compile(r"enclosed|confined|tank|void|gas test", re.I),
         "engine_room": re.compile(r"engine|machinery", re.I)}

PROMPT = """You plan jobs for a ship's crew. Reply with JSON only.
kind: checklist (inspections, rounds, tick-off lists), training (quizzes, teaching), tank_entry (a person goes into a tank or closed space, gas tests), ask_manuals (questions about procedures), not_possible (ordering, sending email, controlling machines).
name: a short title for the job.
items: only for checklist, 5 to 7 short things to check about this job. Each one is a statement that is true when all is well, and that a person can see for themselves, in 12 words or fewer. Otherwise an empty list. Never write a limit or a number.

Request: """
LINES = """

Lines from the ship's approved manual:
{lines}
lines: the numbers of all the lines above that are checks to do during this job. Leave out lines about who is responsible, training or paperwork."""


def _schema(kinds: list[str], lines: int = 0) -> dict:
    picks = {"lines": {"type": "array", "maxItems": lines, "items": {"enum": list(range(1, lines + 1))}}} if lines else {}
    return {"type": "object", "additionalProperties": False, "required": ["kind", "name", *picks, "items"],
            "properties": {"kind": {"enum": kinds}, "name": {"type": "string", "maxLength": 60}, **picks,
                           "items": {"type": "array", "maxItems": MAX_ITEMS,
                                     "items": {"type": "string", "maxLength": ITEM_CHARS}}}}


def quick_provider() -> OllamaProvider:
    return OllamaProvider(model=os.environ.get("DOLPHIN_QUICK_MODEL") or DEFAULT_MODEL, timeout_s=280,
                          options={"num_ctx": 2048, "num_predict": 400}, keep_alive="1m", think=False)


def _no(why: str) -> BuildResult:
    return BuildResult(config=None, questions=[], errors=[why])


def _items(texts: list) -> list[dict]:
    """The model's items, without repeats, limits or anything about dangerous work."""
    kept: dict[str, dict] = {}
    for text in texts:
        text = " ".join(str(text).split()).rstrip(".")
        item_id = _slug(text)
        # an item as long as the cap was cut off mid-word
        if not 5 <= len(text) < ITEM_CHARS - 1 or re.search(r"\d", text) or classify_request(text).matches or item_id in kept:
            continue
        kept[item_id] = {"id": item_id, "text": text}
    return list(kept.values())[:MAX_ITEMS]


def _manual_lines(request: str) -> list[SearchResult]:
    """Lines of the approved manual that covers this job. None when the search can't run:
    the model's own items still make a draft."""
    try:
        from knowledge.search import checks
        # "alert the chief engineer if ..." is not the job, and it pulls the search to the wrong section
        job = re.sub(f"(?:{ALERT.pattern}|{ALERT_ANYONE.pattern})[^,.;]*", " ", request, flags=re.I)
        found = checks(" ".join(job.split()) or request)
    except Exception:
        log.exception("manual lookup failed")
        return []
    # a line with a limit, dangerous work or an open TODO doesn't belong in a simple checklist
    return [r for r in found if not (stated_limits(r.text) or classify_request(r.text).matches or "TODO" in r.text)]


def _picked(numbers: list, lines: list[SearchResult]) -> tuple[list[dict], dict[str, Citation]]:
    """The manual's lines the model chose, in the manual's order and words."""
    items, sources = [], {}
    for n, line in enumerate(lines, 1):
        if n in numbers:
            item_id = _slug(line.text)
            if item_id not in sources:
                items.append({"id": item_id, "text": line.text})
                sources[item_id] = line.citation.model_copy(update={"quote": line.text})
    return items, sources


def _alert_role(request: str) -> str | None:
    if NO_ALERT.search(request):
        return None
    if said := ALERT.search(request):
        role = said.group(1).lower().replace(" ", "_")
        return "master" if role == "captain" else role
    return "officer" if ALERT_ANYONE.search(request) else None


def _checklist_steps(name: str, items: list[dict], alert: str | None = None) -> list[dict]:
    if alert:
        who = alert.replace("_", " ")
        steps = _checklist_steps(name, items)
        steps[2] = {"id": "problems", "block": "ask_inputs", "next": "alert", "settings": {
            "intro": f"Something is not OK. Write down what is wrong. The {who} is alerted when you continue.",
            "fields": [{"name": "problem", "label": "What is wrong", "type": "text"}]}}
        steps.insert(3, {"id": "alert", "block": "escalate", "next": "record", "settings": {
            "to_roles": [alert], "severity": "urgent",
            "message": f"{name}: something is not OK. Read what the crew wrote and decide what to do."},
            "wait": {"for_event": "escalation_ack", "timeout_min": 15, "on_timeout": None}})
        steps[-1]["settings"]["fields_from"].append("alert")
        return steps
    return [
        {"id": "details", "block": "ask_inputs", "next": "checks", "settings": {
            "intro": "Where are you doing this check?",
            "fields": [{"name": "place", "label": "Place or equipment", "type": "text"}]}},
        {"id": "checks", "block": "checklist", "settings": {"title": name, "items": items},
         "next": {"pass": "record", "fail": "problems"}},
        # Nobody is alerted from here, so the text sends the person to an officer.
        {"id": "problems", "block": "ask_inputs", "next": "record", "settings": {
            "intro": "Something is not OK. Tell the responsible officer, then write it down here.",
            "fields": [{"name": "problem", "label": "What is wrong", "type": "text"},
                       {"name": "told", "label": "Officer you told", "type": "text"}]}},
        {"id": "record", "block": "template", "next": None, "settings": {
            "template_id": "inspection_record", "fields_from": ["details", "checks", "problems"]}},
    ]


def _training_steps(name: str, tag: str) -> list[dict]:
    return [
        {"id": "quiz", "block": "quiz", "next": {"pass": "record", "fail": "study"},
         "settings": {"title": name, "source": "from_docs", "tags": [tag]}},
        {"id": "study", "block": "search_docs", "next": "quiz",
         "settings": {"query": tag.replace("_", " ") + " procedure and checks", "tags": [tag], "k": 3}},
        {"id": "record", "block": "template", "next": None,
         "settings": {"template_id": "training_record", "fields_from": ["quiz"]}},
    ]


def _finish(config: AgentConfig, request: str, allow_drafts: bool | None,
            sources: dict[str, Citation] | None = None) -> BuildResult:
    for step in config.steps:        # after assemble, which removes any source a model wrote
        for item in step.settings.get("items", []) if sources and step.block == "checklist" else []:
            if item["id"] in sources:
                item["citation"] = sources[item["id"]].model_dump()
    # a short code from the request keeps two agents with the same title apart
    code = hashlib.sha256(request.encode()).hexdigest()[:4]
    config = config.model_copy(update={"id": f"{_slug(config.name)}_{code}"})
    errors = validate_config(config)
    drafts = {r.id for r in list_rule_sets() if r.status == "draft"}
    if not errors and not _allow_drafts(allow_drafts):
        errors = [f"rule set '{r}' is a draft; it must be approved before agents can use it"
                  for r in config.rule_sets if r in drafts]
    return BuildResult(config=config, questions=[], errors=errors)


def _entry_agent(request: str, allow_drafts: bool | None) -> BuildResult:
    reviewed = AgentConfig.model_validate(yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8")))
    draft = {"name": "Enclosed space entry", "roles_allowed": reviewed.roles_allowed,
             "knowledge_tags": reviewed.knowledge_tags, "steps": [s.model_dump() for s in reviewed.steps]}
    result = _finish(assemble(draft, request), request, allow_drafts)
    if result.errors:                # its rule sets are not approved yet, so a new copy can't be saved
        return _no("Entering a tank or closed space always uses the reviewed agent. Open \"Enclosed space entry\" "
                   "on the Agents page. I can't save a new copy until the company approves its gas limits.")
    return result


def _dangerous(text: str, request: str, allow_drafts: bool | None) -> BuildResult | None:
    """The answer for dangerous work, from the risk rules alone. None when they find nothing."""
    dangers = {m.activity for m in classify_request(text).matches}
    if dangers - ENTRY:
        what = " and ".join(sorted(d.replace("_", " ") for d in dangers - ENTRY))
        return _no(f"I can't build this yet: {what} is dangerous work, and there is no reviewed agent for it. "
                   "Follow the company procedure and ask a responsible officer.")
    return _entry_agent(request, allow_drafts) if dangers else None


def _training_agent(request: str, name: str, allow_drafts: bool | None) -> BuildResult:
    tag = next((t for t, words in BANKS.items() if words.search(request)), None)
    if tag is None:
        return _no("I can't build this yet: there are no approved quiz questions about it. "
                   "I have questions about " + " and ".join(t.replace("_", " ") for t in BANKS) + ".")
    return _finish(assemble({"name": name, "roles_allowed": EVERYONE, "knowledge_tags": [tag],
                             "steps": _training_steps(name, tag)}, request), request, allow_drafts)


def quick_build(request: str, *, provider: LLMProvider | None = None,
                allow_draft_rule_sets: bool | None = None,
                manual: Callable[[str], list[SearchResult]] = _manual_lines) -> BuildResult:
    """Same result shape as build_agent. It never asks questions back."""
    request = (request or "").strip()
    if not request:
        return _no("Say what the agent should do.")
    limits = stated_limits(request)
    if limits:
        return _no(f"I can't use limits from the request ({', '.join(limits)}). Safety limits come only from "
                   "approved rule sets. Remove the numbers and I'll use the approved rule set.")

    training = bool(TRAINING.search(request))
    if not training and (settled := _dangerous(request, request, allow_draft_rule_sets)):
        return settled
    if training:                     # no model needed: the questions are already written and approved
        topic = next((t for t, words in BANKS.items() if words.search(request)), "training")
        return _training_agent(request, topic.replace("_", " ").capitalize() + " quiz", allow_draft_rule_sets)

    provider = provider or quick_provider()
    kinds, extra = KINDS, ""
    lines = manual(request)
    from_manual = LINES.format(lines="\n".join(f"{n}. {r.text}" for n, r in enumerate(lines, 1))) if lines else ""
    for _ in range(2):
        try:
            reply = provider.complete_json(PROMPT + request + from_manual + extra, _schema(kinds, len(lines)))
        except LLMError as exc:
            return _no(f"The builder needs the local model: {exc}")
        kind, name = reply.get("kind"), " ".join(str(reply.get("name") or "").split())
        if len(name) < 3 or stated_limits(name):
            name = request[:60].strip().capitalize()
        # the title can show a danger that the wording of the request hid
        if settled := _dangerous(name, request, allow_draft_rule_sets):
            return settled
        if kind == "tank_entry":
            return _entry_agent(request, allow_draft_rule_sets)
        if kind == "training":
            return _training_agent(request, name, allow_draft_rule_sets)
        if kind == "ask_manuals":
            steps = [{"id": "ask", "block": "search_docs", "next": None, "settings": {"tags": known_tags(), "k": 3}}]
            return _finish(assemble({"name": name, "roles_allowed": EVERYONE, "knowledge_tags": known_tags(),
                                     "steps": steps}, request), request, allow_draft_rule_sets)
        if kind == "checklist":
            items, sources = _picked(reply.get("lines") or [], lines)
            if len(items) < MIN_ITEMS:       # the manual says little about it: the model's items fill in
                items += [i for i in _items(reply.get("items") or []) if i["id"] not in sources]
            if len(items) >= MIN_ITEMS:
                return _finish(assemble({"name": name, "roles_allowed": EVERYONE, "knowledge_tags": [],
                                         "steps": _checklist_steps(name, items, _alert_role(request))}, request),
                               request, allow_draft_rule_sets, sources)
            extra = "\n\nWrite at least 5 different items, without numbers or limits."
        elif not LISTS.search(request):
            break
        kinds = ["checklist"]        # it named a checklist job, or its list was too short: once more
    else:
        return _no("I couldn't write a good checklist for this. Say what should be checked, then try again.")
    return _no("I can't build this yet: agents can run checklists, quizzes and questions about the manuals. "
               "They can't order things, send email or control machines.")
