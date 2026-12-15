"""Fake runtime: runs any valid AgentConfig on the real blocks, in order.

For testing Person A's blocks without Person B's code. It follows `next`
(including loops back to earlier steps), pauses on "waiting" outcomes and on
step waits, and writes one audit event per step. Runs are kept in memory
only: surviving a restart is the LangGraph runtime's job (Person B).

Events sent to a waiting run:
  - to a block that is waiting: its input, e.g. {"values": {...}},
    {"ticked": [...]}, {"answers": [...]}, {"decision": "approve"}
  - to a step wait (escalation_ack / timer): {"ack": true} to continue
    with `next`, or {"timeout": true} to go to `wait.on_timeout`
The API adds "by" (who sent it) from the login token; clients can't set it.
"""

from typing import Any, Callable

from blocks.library import default_blocks
from contracts.models import AgentConfig, AuditEvent
from runtime.steps import MAX_PASSES_PER_STEP, Run, StepRunner


class FakeRuntime(StepRunner):
    def __init__(self, blocks: dict | None = None, audit: Callable[[AuditEvent], None] | None = None):
        super().__init__(blocks or default_blocks(), audit or (lambda e: None))
        self.runs: dict[str, Run] = {}

    def start(self, config: AgentConfig, user_id: str, user_roles: list[str]) -> Run:
        run = self.new_run(config, user_id, user_roles)
        self.runs[run.run_id] = run
        return self._advance(run, None)

    def send(self, run_id: str, event: dict[str, Any]) -> Run:
        run = self.runs[run_id]
        if run.status not in ("waiting_input", "waiting_event"):
            raise ValueError(f"run is {run.status}, not waiting")
        return self._advance(run, event)

    def _advance(self, run: Run, event: dict | None) -> Run:
        run.status = "running"
        while run.current is not None:
            self.execute(run, event)
            event = None
            if run.status != "running":
                return run
        return self.finish(run)
