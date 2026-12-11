"""Day-one contracts shared by Person A and Person B. See docs/build-plan.md."""

from contracts.interfaces import (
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
    BlockSpec,
    BuildResult,
    Citation,
    RuleCheckResult,
    RuleSetSpec,
    SearchResult,
    Step,
    Wait,
)

__all__ = [
    "AgentConfig", "AuditEvent", "BlockSpec", "BuildResult", "Citation",
    "RuleCheckResult", "RuleSetSpec", "SearchResult", "Step", "Wait",
    "LLMProvider", "build_agent", "check_rules", "list_blocks",
    "list_rule_sets", "search", "write_audit",
]
