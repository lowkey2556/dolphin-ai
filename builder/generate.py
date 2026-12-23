"""generate_steps: a job description plus the ship's procedures become an agent's steps.

The local model reads the procedures and lays out the job: which sections belong before,
during and after the work, which of their paragraphs are things to check, what the form
asks for and what to look up. Checklist items are the procedure's own words, copied here
by paragraph number, so the model can't reword or invent a safety step. When no procedure
covers the job, the model writes the items itself and the checklist title says so.

Plain Python turns the content into steps, and decides everything safety depends on:

- an enclosed space entry job always gets the gas test, the permit and the retest loop, in
  that order, built from the rule sets and approval policies, whatever the model wrote;
- risk tier, status and rule sets are set by builder.build.assemble, and the result must
  pass validate_config like every other agent.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from blocks.validate import NUMBER_WITH_UNIT, validate_config
from builder.build import assemble, stated_limits
from builder.llm import LLMError, OllamaProvider
from contracts.interfaces import LLMProvider
from contracts.models import AgentConfig
from knowledge.procedures import Paragraph, load_paragraphs
from rules.risk import classify_request

QUIZ_BANKS = Path(__file__).resolve().parents[1] / "knowledge" / "quiz_banks"
PHASES = ("before", "during", "after")
MAX_SECTIONS = {"before": 2, "during": 2, "after": 1}
MAX_SECTIONS_ENTRY = {"before": 2, "during": 1, "after": 1}
TITLE = {"type": "string", "minLength": 3, "maxLength": 45}


class Job(BaseModel):
    """What a person decides about an agent. The steps are not part of it."""
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    request: str
    roles_allowed: list[str]


@dataclass
class Generated:
    config: AgentConfig | None = None
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)      # for whoever reviews the draft


def _slug(text: str, taken: set[str], limit: int = 28) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if len(base) > limit:
        base = base[:limit + 1].rpartition("_")[0] or base[:limit]
    base = base if base[:1].isalpha() else f"s_{base}".strip("_")
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}_{n}", n + 1
    taken.add(slug)
    return slug


def _obj(**props) -> dict:
    optional = {k[:-1] for k in props if k.endswith("_")}
    props = {k.removesuffix("_"): v for k, v in props.items()}
    return {"type": "object", "additionalProperties": False,
            "required": [k for k in props if k not in optional], "properties": props}


# --- call 1: which procedure sections belong to which part of the job ---

# Headings that never hold steps, left out to keep the prompt short.
NOT_STEPS = re.compile(r"purpose|scope|definition|responsib|reference|signature|approver|acceptance criteria|"
                       r"training and sign-off|drills|^\d+ (general|roles|use of this|records?$)", re.I)


# The gas readings, retests and a NO-GO are their own steps, so these aren't checklists for an entry job.
GAS_TEST = re.compile(r"how to test|readings|testing during|recording|unsafe", re.I)

# Always part of an entry job, picked by the model or not: it tends to stop early and miss
# the section that isolates pipes and power, or the one that counts everybody out.
ENTRY_MUST = {"before": re.compile(r"precondition|pre-?entry (preparation|check)|before testing", re.I),
              "after": re.compile(r"completion", re.I)}


def plan_prompt(job: Job, paragraphs: list[Paragraph], entry: bool) -> tuple[str, dict]:
    most = MAX_SECTIONS_ENTRY if entry else MAX_SECTIONS
    groups = list(dict.fromkeys(p.group for p in paragraphs if "." in p.section and not NOT_STEPS.search(p.heading)
                                and not (entry and GAS_TEST.search(p.heading))))
    titles = {p.doc_id: p.title for p in paragraphs}
    listing = "\n".join(f"{d} ({t}):\n" + "\n".join(f"- {g}" for g in groups if g.startswith(d + " "))
                        for d, t in titles.items())
    prompt = (
        "A ship's crew needs a step-by-step guide for a job. Below are section headings from the ship's "
        "procedures. Reply with JSON only.\n"
        "job_type: 'entry' if people will go into an enclosed space, 'training' if the job is to teach or test "
        "people, otherwise 'inspection'.\n"
        "has_procedure: true only if one of the documents is about this same job. Procedures for a different "
        "job do not count.\n"
        f"before, during, after: up to {most['before']}, {most['during']} and {most['after']} headings, for what to do before starting, while doing "
        "the job, and when finishing. Leave a list empty if nothing fits. Use a heading once.\n"
        + ("The gas readings and the permit are added separately. For before, pick the sections that list the "
           "preconditions, the preparation of the space and what to do before testing.\n" if entry else "") + "\n"
        f"Job: {job.name}. {job.request}\n\nHeadings:\n{listing}")
    if not groups:
        groups = ["none"]
    return prompt, _obj(job_type={"enum": ["entry", "training", "inspection"]}, has_procedure={"type": "boolean"},
                        **{phase: {"type": "array", "maxItems": most[phase], "items": {"enum": groups}}
                           for phase in PHASES})


# --- call 2: the content ---

FORM_FIELDS = {"type": "array", "minItems": 1, "maxItems": 5, "items": {"anyOf": [
    _obj(label=TITLE, type={"enum": ["text", "number", "yes_no", "date"]}),
    _obj(label=TITLE, type={"const": "choice"},
         choices={"type": "array", "minItems": 2, "maxItems": 6, "items": {"type": "string", "maxLength": 40}})]}}
QUESTION = {"type": "string", "minLength": 10, "maxLength": 140}


def content_prompt(job: Job, source: dict[str, list[Paragraph]], kind: str = "inspection",
                   asked: list[str] | None = None) -> tuple[str, dict]:
    form = ("form: up to five details the person types in when they start, such as names, place and date. "
            "Not readings, and nothing a checklist covers."
            + (f" Already asked, so leave out: {', '.join(asked)}." if asked else ""))
    intro = f"You lay out step-by-step guides for ship crews. Reply with JSON only.\n\nJob: {job.name}. {job.request}\n\n"
    if not source:
        items = {"type": "array", "minItems": 4, "maxItems": 10, "items": {"type": "string", "minLength": 8, "maxLength": 90}}
        return (intro + form + "\nchecklists: one to three, in the order the work is done. Each has a title of two "
                "to four words and four to ten items. An item is one specific thing to look at and what good looks "
                "like, in under twelve words. Cover everything the job names. Never write a number: for a pressure, "
                "temperature or date, say it is within the maker's or company's limit.",
                _obj(form=FORM_FIELDS, checklists={"type": "array", "minItems": 1, "maxItems": 3,
                                                   "items": _obj(title=TITLE, items=items)}))
    # limits stay in the rule sets, so the model never sees one
    text = "\n\n".join(f"{key}: {ps[0].heading}\n" + "\n".join(
        f"[{p.ref}] " + NUMBER_WITH_UNIT.sub("the approved limit", p.text) for p in ps) for key, ps in source.items())
    if kind == "training":
        return (intro + form + "\nread: two to four short lessons, in the order to learn them. Each has a title of two "
                "to four words and one question that the procedures below answer. A quiz follows; do not write it.\n\n"
                + text, _obj(form=FORM_FIELDS, read={"type": "array", "minItems": 2, "maxItems": 4,
                                                     "items": _obj(title=TITLE, question=QUESTION)}))
    if kind == "entry":       # every paragraph becomes an item, so the model has nothing to leave out
        return intro + form, _obj(form=FORM_FIELDS)
    return (intro + form + f"\n{', '.join(source)}: each section below becomes a checklist. List every paragraph number "
            "that is something to check or do. Leave out only paragraphs that are background.\n"
            "look_up: one question the crew should read the answer to before they start, about how to do the "
            "hardest part of this job. The sections below answer it.\n\n" + text,
            _obj(form=FORM_FIELDS, look_up=QUESTION, **{key: {
                "type": "array", "minItems": 1, "maxItems": len(ps), "items": {"enum": [p.ref for p in ps]}}
                for key, ps in source.items()}))

# --- content -> steps, in plain Python ---

SAFETY_CORE = Path(__file__).resolve().parents[1] / "configs" / "ese_entry_m1.yaml"   # reviewed by hand
CITES = re.compile(r"\s*\((?:MSC\.|SOLAS|para |appendix |note )(?:[^()]|\([^()]*\))*\)")
# Only true once the gas test has passed and the permit is signed, so it is asked just before going in.
NEEDS_PERMIT = re.compile(r"_v\d|declared safe|atmosphere has been tested|permitted to enter|permit\b.*\bissued", re.I)
GOES_WRONG = re.compile(r"abnormal|if the .* fail|emergency", re.I)       # shown when a check fails, not ticked
ABNORMAL = "Abnormal findings: what to do and who to report to"


def _readable(text: str) -> bool:
    """A small model sometimes drifts into another script when a text reaches its length limit."""
    return not re.search(r"[^\x20-\x7e\u00a0-\u024f\u2010-\u203a]", text)


def _question(text: str, fallback: str) -> str:
    """The question itself, without the answer a small model likes to add after it."""
    first = text.partition("?")[0].strip() + "?"
    return first if "?" in text and _readable(first) else fallback


def heading_title(heading: str) -> str:
    """"3 Pre-entry preparation (responsible person)" -> "Pre-entry preparation"."""
    return re.sub(r"\s*\([^()]*\)$", "", re.sub(r"^\d+\s+(Section \d+: )?", "", heading)).strip()


def item_text(p: Paragraph) -> str | None:
    """The procedure's own words, without clause references and open TODO notes.
    None when it states a limit (rule sets hold those) or nothing is left."""
    text = re.sub(r"(?<=[A-Z])- (?=[A-Z])", "-", CITES.sub("", p.text))      # a PDF line break inside "SMS-ESE-04"
    text = re.sub(r" of _{2,} \w+", "", text)                                # a blank to fill in on paper
    text = " ".join(s for s in re.split(r"(?<=\.)\s+", text) if "TODO" not in s).strip()
    return None if len(text) < 8 or NUMBER_WITH_UNIT.search(text) else text


def _fields(form: list[dict], have: list[dict]) -> list[dict]:
    names, out = {f["name"] for f in have}, list(have)
    known = {w for f in have for w in (f["name"], f["label"].lower())}
    for f in form:
        if not _readable(f["label"]) or f["label"].lower() in known or _slug(f["label"], set()) in names:
            continue
        out.append({"name": _slug(f["label"], names), **{k: f[k] for k in ("label", "type", "choices") if k in f}})
    return out


class _Steps:
    """Steps in running order. `add` links the previous step to the new one."""

    def __init__(self, taken: set[str] = frozenset()):
        self.steps: list[dict] = []
        self.ids: set[str] = set(taken)
        self.open: list[tuple[dict, str | None]] = []     # (step, branch) waiting for whatever comes next

    def add(self, step: dict, branch: str | None = None) -> dict:
        self.link(step["id"])
        self.steps.append(step)
        self.open = [(step, branch)]
        return step

    def link(self, target: str | None) -> None:
        for step, branch in self.open:
            if branch:
                step["next"][branch] = target
            else:
                step["next"] = target
        self.open = []

    def new_id(self, title: str) -> str:
        return _slug(title, self.ids)

    def checklist(self, title: str, items: list[dict], recover: dict | None, message: str,
                  officer: str | None = None) -> dict:
        """A checklist whose failure always goes somewhere: the crew follow the procedure and
        tick again, or call an officer. With no procedure it goes to the officer. `officer` is
        an existing escalate step; otherwise one is added, and the job continues after it."""
        sid = self.new_id(title)
        step = self.add({"id": sid, "block": "checklist", "settings": {"title": title, "items": items},
                         "next": {}}, "pass")
        alert = officer or self.new_id(f"tell officer {title}")
        step["next"]["fail"] = alert
        if recover:
            fix = self.new_id(f"fix {title}")
            step["next"]["fail"] = fix
            self.steps.append({"id": fix, "block": "recover",
                               "settings": {"title": f"{title}: not everything is ticked.", "procedure": recover},
                               "next": {"pass": sid, "fail": alert}})
        if not officer:
            call = {"id": alert, "block": "escalate", "next": None,
                    "settings": {"to_roles": ["officer"], "message": message, "severity": "urgent", "include_steps": [sid]},
                    # TODO-VERIFY: officer response time is a company decision; 15 is a placeholder.
                    "wait": {"for_event": "escalation_ack", "timeout_min": 15, "on_timeout": alert}}
            self.steps.append(call)
            self.open.append((call, None))
        return step


def _words(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in ("the", "and", "are", "has", "been", "have")}


def _repeats(paragraphs: list[Paragraph]) -> dict[str, str]:
    """Paragraphs that only repeat a longer one from another document: ref -> the longer one's ref."""
    out: dict[str, str] = {}
    for p in paragraphs:
        words = _words(item_text(p) or "")
        for q in paragraphs:
            other = _words(item_text(q) or "")
            if p.doc_id != q.doc_id and words and words < other and q.ref not in out:
                out[p.ref] = q.ref
                break
    return out


def _items(paragraphs: list[Paragraph], notes: list[str]) -> list[dict]:
    items, taken = [], set()
    for p in paragraphs:
        text = item_text(p)
        if text is None:
            notes.append(f"{p.ref} is not a checklist item: it states a limit or is unfinished in the procedure")
            continue
        items.append({"id": _slug(text, taken), "text": f"{text} ({p.ref})", "source_tag": p.tags[0]})
    return items


def entry_steps(content: dict, source: dict[str, list[Paragraph]], phases: dict[str, str],
                notes: list[str]) -> list[dict]:
    """The generated form and checklists, placed around the reviewed safety steps: gas test,
    permit check, sign-off, retests and evacuation come from SAFETY_CORE unchanged."""
    core = {s["id"]: s for s in yaml.safe_load(SAFETY_CORE.read_text(encoding="utf-8"))["steps"]}
    parts: dict[str, list[tuple[str, list[Paragraph]]]] = {phase: [] for phase in PHASES}
    ready_for = [p for key, ps in source.items() if phases[key] == "before" for p in ps]
    repeats = _repeats(ready_for)
    notes += [f"{ref} is left out because {other} says the same and more" for ref, other in repeats.items()]
    later = [p for p in ready_for if NEEDS_PERMIT.search(p.text) and p.ref not in repeats]
    skip = {p.ref for p in later} | set(repeats)
    for key, ps in source.items():                     # nothing else in a chosen section is skipped
        kept = [p for p in ps if p.ref not in skip and not re.match(r"Section \d", p.text)]
        if any(item_text(p) for p in kept):
            parts[phases[key]].append((heading_title(ps[0].heading), kept))
    if not parts["before"]:
        raise ValueError("no procedure section lists the preconditions for entry")
    if any(item_text(p) for p in later):
        parts["during"].insert(0, ("Before going in", later))
    tags = [parts["before"][0][1][0].tags[0]]

    pre = _Steps(set(core))
    details = core["space_details"]
    details["settings"]["fields"] = _fields(content["form"], details["settings"]["fields"])
    pre.add(details)
    ready = [pre.checklist(title, _items(ps, notes), core["fix_preconditions"]["settings"]["procedure"], "",
                           officer="escalate_officer")["id"] for title, ps in parts["before"]]
    pre.link("how_to_test")

    inside = _Steps(pre.ids)
    inside.open = [(core["permit_record"], None)]
    for title, ps in parts["during"]:
        inside.checklist(title, _items(ps, notes), {
            "query": "During entry: ventilation, testing, contact with the attendant", "tags": tags}, "",
            officer="escalate_officer")
    inside.link("work_status")

    done = _Steps(inside.ids)
    done.open = [(core["work_status"], "pass")]
    for title, ps in parts["after"]:
        done.checklist(title, _items(ps, notes), {
            "query": "Completion: account for people and equipment, secure the space, close the permit", "tags": tags},
            "The enclosed space entry could not be closed properly. The crew asked for an officer.")
    done.link("close_record")

    core["escalate_officer"]["next"] = ready[0]        # after the officer's help: every check again
    for s in core.values():                            # the officer and the records see the generated checklists
        for key in ("fields_from", "show_steps", "include_steps"):
            if key in s["settings"]:
                s["settings"][key] = [y for x in s["settings"][key] for y in (ready if x == "preconditions" else [x])]
    core["close_record"]["settings"]["fields_from"] += [s["id"] for s in inside.steps + done.steps
                                                        if s["block"] == "checklist"]
    out = list(pre.steps)
    for sid, s in core.items():
        if sid in ("space_details", "preconditions", "fix_preconditions"):
            continue
        out += (done.steps if sid == "close_record" else []) + [s] + (inside.steps if sid == "permit_record" else [])
    return out


def _record(template_id: str, steps: _Steps) -> None:
    sources = [s["id"] for s in steps.steps if s["block"] != "search_docs"]
    steps.add({"id": steps.new_id("record"), "block": "template",
               "settings": {"template_id": template_id, "fields_from": sources}, "next": None})
    steps.link(None)


def training_steps(content: dict, tags: list[str]) -> list[dict]:
    banks = [t for t in tags if (QUIZ_BANKS / f"{t}.yaml").exists()]
    if not banks:
        raise ValueError("there is no reviewed quiz bank for these procedures")
    steps = _Steps()
    steps.add({"id": steps.new_id("trainee"), "block": "ask_inputs", "settings": {"fields": _fields(content["form"], [])}})
    lessons = [steps.add({"id": steps.new_id(x["title"]), "block": "search_docs",
                          "settings": {"query": _question(x["question"], x["title"]), "tags": banks, "k": 3}}) for x in content["read"]]
    quiz = steps.add({"id": steps.new_id("quiz"), "block": "quiz", "next": {"fail": lessons[0]["id"]},
                      "settings": {"title": "What you learned", "source": "from_docs", "tags": banks,
                                   "num_questions": 5, "pass_mark_percent": 80}}, "pass")
    quiz["next"]["fail"] = lessons[0]["id"]            # below the pass mark: read again, then retake
    _record("training_record", steps)
    return steps.steps


def inspection_steps(job: Job, content: dict, source: dict[str, list[Paragraph]], notes: list[str]) -> list[dict]:
    steps = _Steps()
    steps.add({"id": steps.new_id("details"), "block": "ask_inputs", "settings": {"fields": _fields(content["form"], [])}})
    message = "{}: something is not right or could not be checked. An officer is needed."
    if source:
        tag = next(iter(source.values()))[0].tags[0]
        steps.add({"id": steps.new_id("how to"), "block": "search_docs",
                   "settings": {"query": _question(content["look_up"], f"How is this done: {job.name}?"), "tags": [tag], "k": 3}})
        for key, ps in source.items():
            title, chosen = heading_title(ps[0].heading), set(content[key])
            notes += [f"{p.ref} was read but left out: {p.text[:80]}" for p in ps if p.ref not in chosen]
            items = _items([p for p in ps if p.ref in chosen], notes)
            if items:
                steps.checklist(title, items, {"query": ABNORMAL, "tags": [tag]}, message.format(title))
    else:
        notes.append("no procedure on board covers this job, so the items are general good practice: check every one")
        for c in content["checklists"]:
            taken: set[str] = set()
            items = [{"id": _slug(t, taken), "text": t} for t in dict.fromkeys(c["items"])
                     if _readable(t) and not re.search(r"\d", t)]     # a number here is one the model made up
            if not items:
                continue
            step = steps.checklist(c["title"], items, None, message.format(c["title"]))
            step["settings"]["title"] += " (general practice, no company procedure)"
    _record("inspection_record", steps)
    return steps.steps


# --- the whole thing ---

def _ask(provider: LLMProvider, prompt: str, schema: dict) -> dict:
    """One more try if the reply is not usable JSON, worded differently so the answer can differ."""
    try:
        return provider.complete_json(prompt, schema)
    except LLMError as exc:
        if "not JSON" not in str(exc):
            raise
        return provider.complete_json(prompt + "\n\nSend one complete JSON object and nothing else.", schema)


def generate_steps(job: Job, *, provider: LLMProvider | None = None,
                   paragraphs: list[Paragraph] | None = None) -> Generated:
    out = Generated()
    limits = stated_limits(job.request)
    if limits:
        out.errors = [f"The job states its own limits ({', '.join(limits)}). Limits come only from approved rule sets."]
        return out
    provider = provider or OllamaProvider()
    paragraphs = load_paragraphs() if paragraphs is None else paragraphs
    mentions = {m.activity for m in classify_request(f"{job.name}\n{job.request}").matches}
    entry_job = "enclosed_space_entry" in mentions
    try:
        plan = _ask(provider, *plan_prompt(job, paragraphs, entry_job))
        kind = "entry" if entry_job and plan.get("job_type") != "training" else str(plan.get("job_type"))
        source, phases = {}, {}                        # both keyed s1, s2, ... one per checklist
        order = list(dict.fromkeys(p.group for p in paragraphs))
        for phase in PHASES if plan.get("has_procedure") else ():
            picked = set(plan.get(phase) or []) & set(order)
            if kind == "entry" and phase in ENTRY_MUST:
                picked |= {g for g in order if ENTRY_MUST[phase].search(g)}
            for group in sorted(picked, key=order.index):
                if any(ps[0].group == group for ps in source.values()):
                    continue
                if kind == "inspection" and GOES_WRONG.search(group):
                    continue
                key = f"s{len(source) + 1}"
                # numbered paragraphs only: a heading's own text is an intro or a table
                source[key] = [p for p in paragraphs if p.group == group and "." in p.section]
                phases[key] = phase
        docs = {p.doc_id for ps in source.values() for p in ps}
        used = {ps[0].group for ps in source.values()}
        out.notes += [f"section not used: {g}" for g in order
                      if g.split(" ")[0] in docs and g not in used and not NOT_STEPS.search(g.partition(" ")[2])
                      and not (kind == "entry" and GAS_TEST.search(g))]
        if kind != "inspection" and not source:
            out.errors = ["No procedure on board covers this job, and it can't be written without one."]
            return out
        asked = [f["label"] for f in yaml.safe_load(SAFETY_CORE.read_text(encoding="utf-8"))["steps"][0]
                 ["settings"]["fields"]] if kind == "entry" else []
        content = _ask(provider, *content_prompt(job, source, kind, asked))
        tags = list(dict.fromkeys(t for ps in source.values() for p in ps for t in p.tags))
        if kind == "entry":
            steps = entry_steps(content, source, phases, out.notes)
        elif kind == "training":
            steps = training_steps(content, tags)
        else:
            steps = inspection_steps(job, content, source, out.notes)
        config = assemble({"name": job.name, "roles_allowed": job.roles_allowed, "knowledge_tags": tags,
                           "steps": steps}, job.request)
    except LLMError as exc:
        out.errors = [f"Writing the steps needs the local model: {exc}"]
        return out
    except (KeyError, TypeError, ValueError) as exc:
        out.errors = [f"The steps could not be written: {exc}"]
        return out
    out.config = config.model_copy(update={"id": job.id})
    out.errors = validate_config(out.config)
    return out
