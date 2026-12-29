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

GAS_RULE_SETS = {"ese_atmosphere_v1"}
NUMBER_WITH_UNIT = re.compile(r"\d+(\.\d+)?\s*(%|ppm|percent)", re.IGNORECASE)


def _targets(step) -> list[str]:
    nxt = list(step.next.values()) if isinstance(step.next, dict) else [step.next] if step.next else []
    return nxt + ([step.wait.on_timeout] if step.wait and step.wait.on_timeout else [])


def _reachable(steps: dict, start: str, without: str) -> set[str]:
    """Steps a run can get to from `start` without going through the step `without`."""
    seen, todo = set(), [start]
    while todo:
        at = todo.pop()
        if at not in seen and at != without and at in steps:
            seen.add(at)
            todo += _targets(steps[at])
    return seen


def _after_alerts(steps: dict, at: str | None) -> str | None:
    """The first step from `at` on that is not an alert."""
    seen = set()
    while at in steps and at not in seen and steps[at].block == "escalate" and isinstance(steps[at].next, str):
        seen.add(at)
        at = steps[at].next
    return at


def _gas_alert_checks(config: AgentConfig) -> list[str]:
    """A failed gas test always reaches an officer: the next step is an alert that waits to be
    acknowledged. An alert without that wait never shows on an officer's screen."""
    errors = []
    steps = {s.id: s for s in config.steps}
    for step in config.steps:
        if step.block != "rule_check" or step.settings.get("rule_set") not in GAS_RULE_SETS:
            continue
        alert = steps.get(step.next.get("fail")) if isinstance(step.next, dict) else None
        if (alert is None or alert.block != "escalate" or "officer" not in alert.settings.get("to_roles", [])
                or not alert.wait or alert.wait.for_event != "escalation_ack"):
            errors.append(f"step '{step.id}': a failed gas test ('fail') must go to an escalate step that alerts "
                          "the officer and waits for 'escalation_ack'")
    return errors


def _recovery_checks(config: AgentConfig) -> list[str]:
    """Recovery steps never replace a check: "done" must lead back to a step that comes before
    the check that failed, and through that check again. Referring goes to an escalate step."""
    errors = []
    steps = {s.id: s for s in config.steps}
    for step in config.steps:
        if step.block != "recover":
            continue
        if not isinstance(step.next, dict) or set(step.next) != {"pass", "fail"}:
            errors.append(f"step '{step.id}': recover needs next with 'pass' (steps done) and 'fail' (referred)")
            continue
        referred = steps.get(step.next["fail"])
        if referred and referred.block != "escalate":
            errors.append(f"step '{step.id}': 'fail' (referred) must go to an escalate step, not '{referred.id}'")
        back = step.next["pass"]
        for gate in config.steps:
            if (not isinstance(gate.next, dict) or back == gate.id
                    or step.id not in (gate.next.get("fail"), _after_alerts(steps, gate.next.get("fail")))):
                continue
            before = _reachable(steps, config.steps[0].id, without=gate.id)
            after = _reachable(steps, back, without=gate.id)
            repeats = any(gate.id in _targets(steps[s]) for s in after)
            if back not in before or gate.next.get("pass") in after or not repeats:
                errors.append(f"step '{step.id}': 'pass' must lead back through '{gate.id}', the check that failed, "
                              "not past it")
    return errors


def _permit_path_checks(config: AgentConfig) -> list[str]:
    """No way through the steps may reach the sign-off of an entry permit without passing the
    gas check and the permit's validity check. Asked of every route, loops included."""
    errors = []
    policies = load_role_settings().approvals
    steps = {s.id: s for s in config.steps}
    for step in config.steps:
        policy = policies.get(step.settings.get("policy", "")) if step.block == "approval" else None
        if not policy or not policy.validity_rule_set:
            continue
        for rule_set in (*sorted(GAS_RULE_SETS), policy.validity_rule_set):
            seen, todo = set(), [config.steps[0].id]
            while todo:
                at = steps.get(todo.pop())
                if at is None or at.id in seen:
                    continue
                seen.add(at.id)
                gate = (at.block == "rule_check" and at.settings.get("rule_set") == rule_set
                        and not at.settings.get("permit_from"))
                if gate and isinstance(at.next, dict):
                    todo += [t for branch, t in at.next.items() if branch != "pass"]     # what a failed check leads to
                elif not gate:
                    todo += _targets(at)
                else:
                    todo += [at.next] if at.next else []      # one 'next' for pass and fail stops nobody
            if step.id in seen:
                errors.append(f"step '{step.id}': the permit can be signed without passing a rule_check with rule set "
                              f"'{rule_set}'; every route to it must go through that check's 'pass' branch")
    return errors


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
    errors += _recovery_checks(config)
    errors += _permit_path_checks(config)
    errors += _gas_alert_checks(config)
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
