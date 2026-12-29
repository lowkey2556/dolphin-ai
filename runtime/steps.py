"""Shared block execution and audit semantics for both runners."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Literal

from contracts.models import BlockOutcome, RunState
from contracts.models import AgentConfig, AuditEvent, Step

MAX_PASSES_PER_STEP = 50


@dataclass
class Run:
    run_id: str
    config: AgentConfig
    user_id: str
    user_roles: list[str]
    current: str | None
    revision: int = 1
    status: Literal["running", "waiting_input", "waiting_event", "finished", "stopped"] = "running"
    outputs: dict[str, dict] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    passes: dict[str, int] = field(default_factory=dict)
    last_outcome: str | None = None
    message: str = ""
    prompt: dict = field(default_factory=dict)   # what the waiting step needs

    def view(self) -> dict:
        return {"run_id": self.run_id, "agent_id": self.config.id, "status": self.status,
                "current_step": self.current, "message": self.message, "prompt": self.prompt,
                "history": self.history, "outputs": self.outputs}


class StepRunner:
    def __init__(self, blocks: dict, audit: Callable[[AuditEvent], None]):
        self.blocks = blocks
        self.audit = audit

    def new_run(self, config: AgentConfig, user_id: str, user_roles: list[str]) -> Run:
        run = Run(run_id=uuid.uuid4().hex, config=config, user_id=str(user_id), user_roles=user_roles,
                  current=config.steps[0].id)
        self._audit(run, "run_started", {"user_roles": user_roles, "risk_tier": config.risk_tier,
                                         "status": config.status})
        return run

    def _step(self, run: Run) -> Step:
        return next(s for s in run.config.steps if s.id == run.current)

    def _audit(self, run: Run, step: str, payload: dict) -> None:
        self.audit(AuditEvent(action="run_step", run_id=run.run_id, user_id=run.user_id, agent_id=run.config.id,
                              step=step, payload=payload, at=datetime.now(timezone.utc)))

    def _route(self, step: Step, outcome: str) -> str | None:
        if isinstance(step.next, dict):
            return step.next.get("pass" if outcome in ("pass", "done") else "fail")
        return step.next

    def execute(self, run: Run, event: dict | None) -> None:
        step = self._step(run)

        if run.prompt.get("kind") == "wait" and event is not None:   # resuming a step wait
            timed_out = bool(event.get("timeout"))
            self._audit(run, step.id, {"wait": step.wait.for_event, "timed_out": timed_out,
                                       "by": event.get("by")})
            target = step.wait.on_timeout if timed_out and step.wait.on_timeout else self._route(step, run.last_outcome)
            run.prompt = {}
            run.current = target
            return

        run.passes[step.id] = run.passes.get(step.id, 0) + 1
        if run.passes[step.id] > MAX_PASSES_PER_STEP:   # re-escalations count too (contracts-notes #10)
            run.status, run.last_outcome = "stopped", "fail"
            run.message = f"NO-GO: Loop cap reached at step '{step.id}'."
            self._audit(run, step.id, {"stopped": "loop cap", "go": False})
            return

        state = RunState(run_id=run.run_id, agent_id=run.config.id, user_id=run.user_id,
                         user_roles=run.user_roles, step_id=step.id, outputs=run.outputs, event=event,
                         prompt=run.prompt if run.prompt.get("step") == step.id else {})
        result: BlockOutcome = self.blocks[step.block].run(step.settings, state)

        if result.outcome == "waiting":
            run.passes[step.id] -= 1          # waiting is not a pass through the step
            run.status, run.message = "waiting_input", result.message
            run.prompt = {"kind": "input", "step": step.id, "block": step.block, **result.output}
            return

        run.prompt = {}
        run.outputs[step.id] = result.output
        run.last_outcome = result.outcome
        entry = {"step": step.id, "block": step.block, "outcome": result.outcome,
                 "message": result.message, "citations": [c.model_dump() for c in result.citations],
                 "at": datetime.now(timezone.utc).isoformat()}
        run.history.append(entry)
        self._audit(run, step.id, {**entry, "output": result.output,
                                   "by": (state.event or {}).get("by")})

        if step.wait and step.wait.for_event != "approval":
            run.status = "waiting_event"
            run.message = f"Waiting for {step.wait.for_event}" + (
                f" (timeout {step.wait.timeout_min} min)" if step.wait.timeout_min else "")
            run.prompt = {"kind": "wait", "step": step.id, "for_event": step.wait.for_event,
                          "timeout_min": step.wait.timeout_min}
            return
        run.current = self._route(step, result.outcome)

    def finish(self, run: Run) -> Run:
        run.status, run.message, run.prompt = "finished", "Run finished.", {}
        self._audit(run, "run_finished", {"last_outcome": run.last_outcome})
        return run
