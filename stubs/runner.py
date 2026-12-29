"""Stub blocks and a stub sequential runner (M0 only).

Not the persistent runtime (Person B) and not the M1 fake runtime on real
blocks. Stub blocks return canned results. The stub rule_check fails on its
first call and passes after, so the escalate -> retest loop is exercised.
Waits are resolved at once as if the event arrived.
"""

from dataclasses import dataclass, field

from contracts.models import AgentConfig, Step

MAX_PASSES_PER_STEP = 50   # plan: the runtime caps loops per run


@dataclass
class StubRun:
    trace: list[dict] = field(default_factory=list)
    outputs: dict[str, dict] = field(default_factory=dict)
    finished: bool = False
    error: str | None = None


def _stub_block(step: Step, run: StubRun) -> tuple[str, dict]:
    calls = sum(1 for t in run.trace if t["block"] == step.block)
    match step.block:
        case "ask_inputs":
            return "done", {f["name"]: f"<stub {f['name']}>" for f in step.settings["fields"]}
        case "checklist":
            return "pass", {i["id"]: True for i in step.settings["items"]}
        case "search_docs":
            return "done", {"results": [{"text": "<stub passage>", "citation": {
                "doc_id": "SMS-ESE-03", "section": "4", "page": 1, "quote": "<stub>"}}]}
        case "rule_check":
            outcome = "fail" if calls == 0 else "pass"
            return outcome, {"rule_set": step.settings["rule_set"], "stub_outcome": outcome}
        case "escalate":
            return "done", {"acknowledged_by": "<stub officer>"}
        case "recover":
            return "pass", {"choice": "steps"}
        case "approval":
            return "pass", {"approved_by": "<stub officer>"}
        case "quiz":
            return "pass", {"score_percent": 100}
        case "template":
            return "done", {"template_id": step.settings["template_id"], "filled": True}
    raise KeyError(step.block)


def run_stub(config: AgentConfig) -> StubRun:
    steps = {s.id: s for s in config.steps}
    passes: dict[str, int] = {}
    run = StubRun()
    current: str | None = config.steps[0].id
    while current is not None:
        step = steps[current]
        passes[current] = passes.get(current, 0) + 1
        if passes[current] > MAX_PASSES_PER_STEP:
            run.error = f"loop cap reached at step '{current}'"
            return run
        outcome, output = _stub_block(step, run)
        run.outputs[step.id] = output
        run.trace.append({"step": step.id, "block": step.block, "outcome": outcome,
                          "waited_for": step.wait.for_event if step.wait else None})
        if isinstance(step.next, dict):
            current = step.next.get("pass" if outcome in ("pass", "done") else "fail")
        else:
            current = step.next
    run.finished = True
    return run
