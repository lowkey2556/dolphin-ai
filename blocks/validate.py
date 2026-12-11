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
    risk = classify_request(config.purpose)
    if risk.tier == "safety_critical" and config.risk_tier != "safety_critical":
        terms = ", ".join(sorted({m.term for m in risk.matches}))
        errors.append(f"risk_tier must be 'safety_critical': the request mentions {terms}")

    # Belt and braces: no threshold-looking numbers anywhere in step settings text.
    for step in config.steps:
        if NUMBER_WITH_UNIT.search(str(step.settings)):
            errors.append(f"step '{step.id}': settings contain a number with a unit; "
                          "limits must come from an approved rule set")
    return errors
