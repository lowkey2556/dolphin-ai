"""The one Block.run() interface every block implements.

PROPOSED for contracts/ (docs/contracts-notes.md item 3). It lives here until
Person B agrees it; then it moves to contracts/ unchanged.

The runtime owns RunState and the step order. A block only reads the state
and returns a BlockOutcome; it never changes the state or picks the next step.
"""

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from contracts.models import BlockSpec, Citation


class RunState(BaseModel):
    run_id: str
    agent_id: str
    user_id: str
    user_roles: list[str] = Field(default_factory=list)
    step_id: str                                  # the step being run now
    outputs: dict[str, dict[str, Any]] = Field(default_factory=dict)  # latest output per step id
    event: dict[str, Any] | None = None           # what the user or an event supplied for this step:
                                                  # input values, ticked items, quiz answers,
                                                  # an approval decision, a question


class BlockOutcome(BaseModel):
    outcome: Literal["pass", "fail", "done", "waiting"]
    # pass/fail: follow next["pass"/"fail"]; done: follow next (or "pass");
    # waiting: this step needs input or an event before it can finish
    output: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)
    message: str = ""


class Block(Protocol):
    spec: BlockSpec

    def run(self, settings: dict, state: RunState) -> BlockOutcome: ...
