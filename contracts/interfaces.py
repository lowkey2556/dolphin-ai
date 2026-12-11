"""Shared function signatures, copied from docs/build-plan.md "Day-one contracts".

The bodies here only raise NotImplementedError. Each owner provides the real
implementation in their own package with exactly this signature:

    list_blocks, list_rule_sets, search, check_rules, write_audit  -> Person A
    build_agent, LLMProvider                                       -> Person B
"""

from typing import Protocol

from contracts.models import (
    AuditEvent,
    BlockSpec,
    BuildResult,
    RuleCheckResult,
    RuleSetSpec,
    SearchResult,
)


def list_blocks() -> list[BlockSpec]:
    raise NotImplementedError("Person A: blocks.registry.list_blocks")


def list_rule_sets() -> list[RuleSetSpec]:
    raise NotImplementedError("Person A: rules.registry.list_rule_sets")


def build_agent(request: str, answers: dict[str, str] | None = None) -> BuildResult:
    raise NotImplementedError("Person B: builder")


class LLMProvider(Protocol):   # Person B; Ollama now, a free hosted API later
    def complete_json(self, prompt: str, schema: dict) -> dict: ...


def search(query: str, tags: list[str], k: int = 5) -> list[SearchResult]:
    raise NotImplementedError("Person A: knowledge.search (M1)")


def check_rules(rule_set: str, readings: dict[str, float]) -> list[RuleCheckResult]:
    raise NotImplementedError("Person A: rules.check (M1)")


def write_audit(event: AuditEvent) -> None:   # Person A; append-only
    raise NotImplementedError("Person A: records.audit (M1)")
