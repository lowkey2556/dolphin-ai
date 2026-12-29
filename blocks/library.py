"""Real implementations of the 9 blocks, all behind Block.run(settings, state).

Blocks never pick the next step and never change state; they return an
outcome. "waiting" means the step needs input or an event (state.event)
before it can finish. No block calls an LLM, so all of them work offline
(search falls back to keyword-only without models).
"""

import hashlib
import logging
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from string import Template
from typing import Any, Callable

import yaml

from contracts.models import BlockOutcome, RunState
from blocks.registry import get_block
from contracts.models import Citation, SearchResult
from rules.check import UnknownRuleSet, all_passed, check_rules
from rules.roles import NoApprovers, approvers_for

log = logging.getLogger(__name__)

TEMPLATES = Path(__file__).with_name("templates")
QUIZ_BANKS = Path(__file__).resolve().parents[1] / "knowledge" / "quiz_banks"


class AskInputs:
    spec = get_block("ask_inputs")

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        fields = settings["fields"]
        if not state.event or "values" not in state.event:
            return BlockOutcome(outcome="waiting", output={"fields": fields}, message=settings.get("intro", ""))
        raw: dict = state.event["values"]
        values, errors = {}, []
        for f in fields:
            name, required = f["name"], f.get("required", True)
            v = raw.get(name)
            if v is None or v == "":
                if required:
                    errors.append(f"{f['label']} is required")
                continue
            try:
                values[name] = _convert(f, v)
            except ValueError as exc:
                errors.append(f"{f['label']}: {exc}")
        if errors:
            return BlockOutcome(outcome="waiting", output={"fields": fields, "errors": errors},
                                message="; ".join(errors))
        return BlockOutcome(outcome="done", output={"values": values})


def _convert(field: dict, v: Any) -> Any:
    t = field["type"]
    if t == "number":
        if isinstance(v, bool):
            raise ValueError("must be a number")
        try:
            # Keep the text form so rule checks compare exactly what was typed.
            float(v)
        except (TypeError, ValueError):
            raise ValueError("must be a number") from None
        return v if isinstance(v, (int, float)) else str(v).strip()
    if t == "choice":
        if v not in field.get("choices", []):
            raise ValueError(f"must be one of {field.get('choices')}")
        return v
    if t == "yes_no":
        if isinstance(v, bool):
            return v
        if str(v).lower() in ("yes", "no"):
            return str(v).lower() == "yes"
        raise ValueError("must be yes or no")
    if t == "date":
        return date.fromisoformat(str(v)).isoformat()
    return str(v)


class SearchDocs:
    spec = get_block("search_docs")

    def __init__(self, search_fn: Callable[[str, list[str], int], list[SearchResult]] | None = None):
        self._search = search_fn

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        query = settings.get("query") or (state.event or {}).get("question")
        if not query:
            return BlockOutcome(outcome="waiting", message="Ask a question about the procedure.")
        if self._search is None:
            from knowledge.search import search as default_search
            self._search = default_search
        results = self._search(query, settings["tags"], settings.get("k", 5))
        if not results:
            return BlockOutcome(outcome="done", output={"query": query, "results": []},
                                message="No approved document answers this. Ask a responsible officer.")
        return BlockOutcome(outcome="done",
                            output={"query": query, "results": [r.model_dump() for r in results]},
                            citations=[r.citation for r in results])


class RuleCheck:
    spec = get_block("rule_check")

    def __init__(self, rules_dir: Path | None = None):
        self._rules_dir = rules_dir

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        src = settings["readings_from"]
        readings = state.outputs.get(src, {}).get("values")
        if readings is None:
            return BlockOutcome(outcome="fail", message=f"No readings from step '{src}'. Entry not allowed.",
                                output={"rule_set": settings["rule_set"], "results": []})
        readings = _with_permit_hours(_with_calibration_days(readings), settings, state)
        kwargs = {"rules_dir": self._rules_dir} if self._rules_dir else {}
        try:
            results = check_rules(settings["rule_set"], readings, **kwargs)
        except UnknownRuleSet:
            return BlockOutcome(outcome="fail", message=f"Unknown rule set '{settings['rule_set']}'.",
                                output={"rule_set": settings["rule_set"], "results": []})
        ok = all_passed(results)
        failed = [r.message for r in results if not r.passed]
        output = {"rule_set": settings["rule_set"], "results": [r.model_dump() for r in results], "go": ok,
                  "checked_at": datetime.now(timezone.utc).isoformat()}
        if "PERMIT_VALID_UNTIL" in readings:
            output["permit_valid_until"] = readings["PERMIT_VALID_UNTIL"]
        return BlockOutcome(
            outcome="pass" if ok else "fail",
            output=output,
            message="GO: all readings within the approved limits." if ok
            else "NO-GO: " + " ".join(failed))


CALIBRATION_DATE_FIELD = "calibration_valid_until"


def _with_calibration_days(readings: dict) -> dict:
    """Add CAL_DAYS_LEFT (days until the detector's calibration runs out) from its date.

    check_rules takes numbers only, so the date becomes a number here. No date, or an
    unreadable one, leaves CAL_DAYS_LEFT out, which check_rules reports as MISSING.
    """
    out = {k: v for k, v in readings.items() if k not in DERIVED}   # never trust typed-in values
    try:
        until = date.fromisoformat(str(readings[CALIBRATION_DATE_FIELD]))
    except (KeyError, ValueError):
        return out
    # shortcut: "today" is the UTC date, so near midnight a ship ahead of UTC is a day early; use ship time once runs carry it
    out["CAL_DAYS_LEFT"] = (until - datetime.now(timezone.utc).date()).days
    return out


PERMIT_HOURS_FIELD = "permit_valid_hours"
DERIVED = ("CAL_DAYS_LEFT", "PERMIT_HOURS", "PERMIT_HOURS_LEFT", "PERMIT_VALID_UNTIL")


def _with_permit_hours(readings: dict, settings: dict, state: RunState) -> dict:
    """Add PERMIT_HOURS (validity asked for) and PERMIT_HOURS_LEFT for the permit rule set.

    With "permit_from", hours left count down from when that step issued the permit: an
    approval step that approved it, or the permit rule_check that passed. If it hasn't been
    issued, PERMIT_HOURS_LEFT is left out (MISSING, so fail).
    Without it the permit isn't issued yet, so hours left equals the hours asked for.
    """
    out = dict(readings)   # typed-in derived values were already dropped by _with_calibration_days
    try:
        hours = Decimal(str(readings[PERMIT_HOURS_FIELD]))
    except (KeyError, InvalidOperation, ValueError):
        return out
    if not hours.is_finite():
        return out
    out["PERMIT_HOURS"] = readings[PERMIT_HOURS_FIELD]
    src = settings.get("permit_from")
    if not src:
        out["PERMIT_HOURS_LEFT"] = readings[PERMIT_HOURS_FIELD]
        return out
    issued = state.outputs.get(src) or {}
    if issued.get("approved") is True:
        at = issued.get("at")
    elif issued.get("go") is True and issued.get("rule_set") == settings["rule_set"]:
        at = issued.get("checked_at")
    else:
        return out
    try:
        issued_at = datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return out
    valid_until = issued_at + timedelta(hours=float(hours))
    left = (valid_until - datetime.now(timezone.utc)).total_seconds() / 3600
    out["PERMIT_HOURS_LEFT"] = round(left, 4)
    out["PERMIT_VALID_UNTIL"] = valid_until.isoformat()
    return out


class Checklist:
    spec = get_block("checklist")

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        items = settings["items"]
        if not state.event or "ticked" not in state.event:
            return BlockOutcome(outcome="waiting", output={"title": settings["title"], "items": items})
        ticked = set(state.event["ticked"])
        missing = [i["text"] for i in items if i.get("required", True) and i["id"] not in ticked]
        return BlockOutcome(outcome="fail" if missing else "pass",
                            output={"ticked": sorted(ticked & {i["id"] for i in items}), "missing": missing},
                            message=("Not done: " + "; ".join(missing)) if missing else "All items done.")


class Quiz:
    spec = get_block("quiz")

    def _questions(self, settings: dict, state: RunState) -> list[dict]:
        if settings["source"] == "fixed":
            return settings["questions"]
        bank: list[dict] = []
        for tag in settings.get("tags", []):
            path = QUIZ_BANKS / f"{tag}.yaml"
            if path.exists():
                bank += yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
        # Same run + step always draws the same questions, so scoring matches what was shown.
        seed = int(hashlib.sha256(f"{state.run_id}:{state.step_id}".encode()).hexdigest(), 16)
        n = min(settings.get("num_questions", 5), len(bank))
        return random.Random(seed).sample(bank, n)

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        questions = self._questions(settings, state)
        if not questions:
            return BlockOutcome(outcome="fail", message="No quiz questions available for these tags.")
        public = [{"text": q["text"], "choices": q["choices"]} for q in questions]
        if not state.event or "answers" not in state.event:
            return BlockOutcome(outcome="waiting", output={"title": settings["title"], "questions": public})
        answers = state.event["answers"]
        marked, citations = [], []
        for i, q in enumerate(questions):
            given = answers[i] if i < len(answers) else None
            marked.append({"text": q["text"], "given": given, "correct": q["answer_index"],
                           "right": given == q["answer_index"], "explanation": q.get("explanation", "")})
            if "citation" in q:
                citations.append(Citation(**q["citation"]))
        score = round(100 * sum(m["right"] for m in marked) / len(marked))
        pass_mark = settings.get("pass_mark_percent", 80)
        return BlockOutcome(outcome="pass" if score >= pass_mark else "fail",
                            output={"score_percent": score, "pass_mark_percent": pass_mark, "marked": marked},
                            citations=citations, message=f"Score {score}% (pass mark {pass_mark}%).")


class Approval:
    spec = get_block("approval")

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        src = settings.get("space_type_from")
        space_type = (state.outputs.get(src) or {}).get("values", {}).get("space_type") if src else None
        try:
            roles = approvers_for(settings["policy"], space_type)
        except NoApprovers as exc:     # can't tell who may approve: never let anyone approve
            return BlockOutcome(outcome="waiting", output={"subject": settings["subject"], "approver_roles": []},
                                message=f"Cannot ask for approval: {exc}.")
        shown = {s: state.outputs.get(s) for s in settings.get("show_steps", [])}
        ev = state.event or {}
        if "decision" not in ev:
            return BlockOutcome(outcome="waiting", output={"subject": settings["subject"],
                                                          "approver_roles": roles, "shown": shown},
                                message=f"Waiting for approval by: {', '.join(roles)}.")
        by = ev.get("by") or {}
        if not set(by.get("roles", [])) & set(roles):
            return BlockOutcome(outcome="waiting", output={"subject": settings["subject"], "approver_roles": roles},
                                message=f"{by.get('username', 'This user')} may not approve; needs one of {roles}.")
        if str(by.get("user_id")) == str(state.user_id):
            return BlockOutcome(outcome="waiting", output={"subject": settings["subject"], "approver_roles": roles},
                                message="The person running the agent cannot approve their own request.")
        approved = ev["decision"] == "approve"
        return BlockOutcome(outcome="pass" if approved else "fail",
                            output={"subject": settings["subject"], "approved": approved,
                                    "by": {k: by.get(k) for k in ("user_id", "username", "roles")},
                                    "comment": ev.get("comment", ""),
                                    "at": datetime.now(timezone.utc).isoformat()},
                            message=("Approved" if approved else "Rejected") + f" by {by.get('username')}.")


class Escalate:
    spec = get_block("escalate")

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        alert = {"to_roles": settings["to_roles"], "message": settings["message"],
                 "severity": settings.get("severity", "urgent"),
                 "context": {s: state.outputs.get(s) for s in settings.get("include_steps", [])},
                 "raised_by": state.user_id, "at": datetime.now(timezone.utc).isoformat()}
        ack = (state.event or {}).get("ack_by")
        if ack:
            alert["acknowledged_by"] = ack
        # Delivery (screen alert, alarm panel) is the app's job; the alert is
        # recorded in the run output and the audit log.
        return BlockOutcome(outcome="done", output={"alert": alert},
                            message=f"{alert['severity'].upper()} alert sent to {', '.join(settings['to_roles'])}.")


class Recover:
    """A check failed: the person follows the procedure's steps, or refers it to an officer.

    The steps come from the approved documents, looked up when the check fails, never from
    the config or a language model. Neither choice changes the failed result: validate_config
    makes sure "pass" leads back through the check that failed.
    """
    spec = get_block("recover")

    def __init__(self, procedure_fn: Callable[[str, list[str]], list[SearchResult]] | None = None):
        self._procedure = procedure_fn

    def lookup(self, procedure: dict) -> list[SearchResult]:
        """The matching section, or nothing if the lookup fails: crew can then still refer it."""
        try:
            if self._procedure is None:
                from knowledge.search import procedure as default_procedure
                self._procedure = default_procedure
            return self._procedure(procedure["query"], procedure["tags"])
        except Exception:
            log.exception("procedure lookup failed")
            return []

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        choice = (state.event or {}).get("choice")
        if choice == "refer":
            return BlockOutcome(outcome="fail", message="Referred to an officer.",
                                output={"choice": "refer", "comment": str(state.event.get("comment") or "")})
        # Answers are judged against the steps this person was shown, which are also what is recorded.
        steps = state.prompt.get("steps") if "steps" in state.prompt else None
        if steps is None:
            steps = [r.model_dump() for r in self.lookup(settings["procedure"])]
        if choice == "steps" and steps:
            return BlockOutcome(outcome="pass", output={"choice": "steps", "steps": steps},
                                citations=[Citation(**s["citation"]) for s in steps],
                                message="Recovery steps done. The check is repeated.")
        return BlockOutcome(outcome="waiting", output={"title": settings["title"], "steps": steps},
                            message="" if steps else "No approved document covers this. Refer it to an officer.")


class TemplateBlock:
    spec = get_block("template")

    def run(self, settings: dict, state: RunState) -> BlockOutcome:
        tpl = Template((TEMPLATES / f"{settings['template_id']}.md").read_text(encoding="utf-8"))
        sections = []
        for step_id in settings.get("fields_from", []):
            out = state.outputs.get(step_id)
            sections.append(f"## {step_id}\n\n" + (_render(out) if out else "_not completed_"))
        text = tpl.substitute(run_id=state.run_id, agent_id=state.agent_id, user_id=state.user_id,
                              generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                              body="\n\n".join(sections))
        return BlockOutcome(outcome="done", output={"template_id": settings["template_id"], "document": text})


def _render(value: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(value, dict):
        return "\n".join(f"{pad}- **{k}**:" + ("\n" + _render(v, indent + 1) if isinstance(v, (dict, list)) and v
                                              else f" {v}") for k, v in value.items())
    if isinstance(value, list):
        return "\n".join(f"{pad}- " + (_render(v, indent + 1).lstrip() if isinstance(v, (dict, list)) else str(v))
                         for v in value) or f"{pad}- (none)"
    return f"{pad}{value}"


def default_blocks(**overrides) -> dict[str, Any]:
    blocks = {"ask_inputs": AskInputs(), "search_docs": SearchDocs(), "rule_check": RuleCheck(),
              "checklist": Checklist(), "quiz": Quiz(), "approval": Approval(),
              "escalate": Escalate(), "recover": Recover(), "template": TemplateBlock()}
    blocks.update(overrides)
    return blocks
