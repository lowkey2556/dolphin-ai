"""A graph invocation runs from one durable pause to the next.

Only committed pauses and terminal results are visible. The config snapshot,
step counters and audit rows commit together, even across multiple API workers.
"""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from blocks.library import default_blocks
from contracts.models import AgentConfig
from records.audit import append_audit
from records.db import connect
from runtime.steps import MAX_PASSES_PER_STEP, Run, StepRunner

snapshot = TypeAdapter(Run)


class State(TypedDict):
    run: Run
    event: dict | None


def advance(engine: StepRunner, run: Run, event: dict | None) -> Run:
    # Internal names avoid LangGraph reserved characters in user step IDs.
    nodes = {step.id: f"step_{i}" for i, step in enumerate(run.config.steps)}
    graph = StateGraph(State)

    def route(state: State) -> str:
        current = state["run"]
        if current.status != "running" or current.current is None:
            return END
        return nodes[current.current]

    def execute(state: State) -> State:
        current = state["run"]
        engine.execute(current, state["event"])
        return {"run": current, "event": None}

    run.status = "running"
    graph.add_edge(START, nodes[run.current])
    for node in nodes.values():
        graph.add_node(node, execute)
        graph.add_conditional_edges(node, route)
    # Let Dolphin stop loops with an audited NO-GO before LangGraph's limit.
    limit = len(nodes) * (MAX_PASSES_PER_STEP + 1) + 5
    result = graph.compile().invoke({"run": run, "event": event}, {"recursion_limit": limit})
    run = result["run"]
    return engine.finish(run) if run.current is None else run


class GraphRuntime:
    def __init__(self, blocks: dict | None = None):
        self.blocks = blocks or default_blocks()

    def get(self, run_id: str) -> Run | None:
        with connect() as conn:
            row = conn.execute("SELECT state FROM run_checkpoints WHERE run_id = %s", (run_id,)).fetchone()
        return snapshot.validate_python(row["state"]) if row else None

    def start(self, config: AgentConfig, user_id: str, user_roles: list[str]) -> Run:
        events = []
        engine = StepRunner(self.blocks, events.append)
        run = advance(engine, engine.new_run(config, user_id, user_roles), None)
        with connect() as conn:
            conn.execute("INSERT INTO run_checkpoints (run_id, state) VALUES (%s, %s)",
                         (run.run_id, Jsonb(snapshot.dump_python(run, mode="json"))))
            for event in events:
                append_audit(conn, event)
        return run

    def send(self, reviewed: Run, event: dict) -> Run:
        if reviewed.status not in ("waiting_input", "waiting_event"):
            raise ValueError(f"run is {reviewed.status}, not waiting")
        with connect() as conn:
            row = conn.execute("SELECT state FROM run_checkpoints WHERE run_id = %s FOR UPDATE",
                               (reviewed.run_id,)).fetchone()
            if not row or row["state"]["revision"] != reviewed.revision:
                raise ValueError("Run changed while answering. Reload it.")
            run = snapshot.validate_python(row["state"])
            if run.status == "waiting_event" and not (
                (event.get("ack") is True and not event.get("timeout")) or
                (event.get("timeout") is True and not event.get("ack"))
            ):
                raise ValueError("Expected an acknowledgement or timeout")
            events = []
            run = advance(StepRunner(self.blocks, events.append), run, event)
            run.revision += 1
            conn.execute("UPDATE run_checkpoints SET state = %s WHERE run_id = %s",
                         (Jsonb(snapshot.dump_python(run, mode="json")), run.run_id))
            for entry in events:
                append_audit(conn, entry)
        return run
