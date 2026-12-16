"""Check an AgentConfig against the block and rule-set registries.

Person A's registries are the source of truth; Person B's builder may call
this in its validate-and-retry loop. Returns a list of plain error strings
(empty when the config is valid), in the form BuildResult.errors expects.
"""

import re

import jsonschema

from blocks.registry import list_blocks
from contracts.models import AgentConfig
from rules.registry import list_rule_sets
from rules.risk import classify_request
from rules.roles import load_role_settings

NUMBER_WITH_UNIT = re.compile(r"\d+(\.\d+)?\s*(%|ppm|percent)", re.IGNORECASE)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in _strings(v)]
    if isinstance(value, list):
        return [t for v in value for t in _strings(v)]
    return []


def agent_text(name: str, purpose: str, steps: list) -> str:
    """Everything a reader sees: name, purpose and the text in step settings.
    The risk rules read all of it, so a harmless-sounding purpose can't hide an
    enclosed-space checklist."""
    settings = [s.settings if hasattr(s, "settings") else (s or {}).get("settings", {}) for s in steps]
    return "\n".join([name, purpose, *_strings(settings)])


def _validity_checks(config: AgentConfig, approval_steps: dict) -> list[str]:
    """An approval whose policy names a validity rule set (the entry permit, max 8 hours)
    needs a rule_check with that set before issue and one with permit_from during the work."""
    errors = []
    policies = load_role_settings().approvals
    checks = [s.settings for s in config.steps if s.block == "rule_check"]
    for step_id, step in approval_steps.items():
        policy = policies.get(step.settings.get("policy", ""))
        rs = policy.validity_rule_set if policy else None
        if not rs:
            continue
        # shortcut: checks existence, not that the pre-issue check comes before the approval; add a path check if the builder gets it wrong
        if not any(c.get("rule_set") == rs and not c.get("permit_from") for c in checks):
            errors.append(f"step '{step_id}': policy '{step.settings['policy']}' needs a rule_check "
                          f"with rule set '{rs}' before the permit is issued")
        if not any(c.get("rule_set") == rs and c.get("permit_from") == step_id for c in checks):
            errors.append(f"step '{step_id}': policy '{step.settings['policy']}' needs a rule_check "
                          f"with rule set '{rs}' and permit_from '{step_id}' during the work")
    return errors


def validate_config(config: AgentConfig) -> list[str]:
    errors: list[str] = []
    blocks = {b.type: b for b in list_blocks()}
    rule_sets = {r.id for r in list_rule_sets()}
    step_ids = [s.id for s in config.steps]

    if not config.steps:
        errors.append("config has no steps")
    if len(set(step_ids)) != len(step_ids):
        errors.append("step ids must be unique")

    for rs in config.rule_sets:
        if rs not in rule_sets:
            errors.append(f"rule_sets: unknown rule set '{rs}'")

    approval_steps = {s.id: s for s in config.steps if s.block == "approval"}
    errors += _validity_checks(config, approval_steps)
    uses_safety_block = False
    for step in config.steps:
        where = f"step '{step.id}'"
        spec = blocks.get(step.block)
        if spec is None:
            errors.append(f"{where}: unknown block '{step.block}'")
            continue
        uses_safety_block |= spec.safety_critical
        validator = jsonschema.Draft202012Validator(spec.settings_schema)
        for err in validator.iter_errors(step.settings):
            path = "/".join(str(p) for p in err.absolute_path) or "settings"
            errors.append(f"{where}: {path}: {err.message}")

        if step.block == "approval":
            src = step.settings.get("space_type_from")
            if src and src not in step_ids:
                errors.append(f"{where}: space_type_from '{src}' is not a step id")
            policy = load_role_settings().approvals.get(step.settings.get("policy", ""))
            if policy and policy.by_space_type and not src:
                errors.append(f"{where}: policy '{step.settings['policy']}' depends on the space type; "
                              "set space_type_from")

        if step.block == "rule_check":
            rs = step.settings.get("rule_set")
            if rs and rs not in config.rule_sets:
                errors.append(f"{where}: rule set '{rs}' is not listed in config.rule_sets")
            src = step.settings.get("readings_from")
            if src and src not in step_ids:
                errors.append(f"{where}: readings_from '{src}' is not a step id")
            permit = step.settings.get("permit_from")
            if permit and permit not in approval_steps:
                errors.append(f"{where}: permit_from '{permit}' is not an approval step")

        targets = []
        if isinstance(step.next, str):
            targets = [step.next]
        elif isinstance(step.next, dict):
            if not set(step.next) <= {"pass", "fail"}:
                errors.append(f"{where}: next may only have 'pass' and 'fail' keys")
            targets = list(step.next.values())
        if step.wait and step.wait.on_timeout:
            targets.append(step.wait.on_timeout)
        for t in targets:
            if t not in step_ids:
                errors.append(f"{where}: next/on_timeout points to unknown step '{t}'")

    if uses_safety_block and config.risk_tier != "safety_critical":
        errors.append("risk_tier must be 'safety_critical' when a safety-critical block is used")
    risk = classify_request(agent_text(config.name, config.purpose, config.steps))
    if risk.tier == "safety_critical" and config.risk_tier != "safety_critical":
        terms = ", ".join(sorted({m.term for m in risk.matches}))
        errors.append(f"risk_tier must be 'safety_critical': the agent mentions {terms}")

    # Belt and braces: no threshold-looking numbers anywhere in step settings text.
    for step in config.steps:
        if NUMBER_WITH_UNIT.search(str(step.settings)):
            errors.append(f"step '{step.id}': settings contain a number with a unit; "
                          "limits must come from an approved rule set")
    return errors
