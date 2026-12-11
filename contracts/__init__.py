"""Day-one contracts shared by Person A and Person B. See docs/build-plan.md."""

from contracts.interfaces import (
    Block,
    LLMProvider,
    build_agent,
    check_rules,
    list_blocks,
    list_rule_sets,
    search,
    write_audit,
)
from contracts.models import (
    AgentConfig,
    AuditEvent,
    BlockOutcome,
    BlockSpec,
    BuildResult,
    Citation,
    Question,
    RuleCheckResult,
    RuleSetSpec,
    RunState,
    SearchResult,
    Step,
    Wait,
)

__all__ = [
    "AgentConfig", "AuditEvent", "BlockOutcome", "BlockSpec", "BuildResult", "Citation",
    "Question", "RuleCheckResult", "RuleSetSpec", "RunState", "SearchResult", "Step", "Wait",
    "Block", "LLMProvider", "build_agent", "check_rules", "list_blocks",
    "list_rule_sets", "search", "write_audit",
]
