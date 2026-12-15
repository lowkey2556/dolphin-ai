"""check_rules(): Person A's implementation of the contract. Plain Python, no LLM.

Every limit comes from an approved rule-set file. Comparisons use Decimal on
the reading's text form, so 0.1-style float noise can't flip a result.
A missing, non-numeric or negative reading fails. A rule whose limit is still
TODO (e.g. an OEL not yet chosen) fails with "limit not configured".
"""

import math
from decimal import Decimal, InvalidOperation
from pathlib import Path

from contracts.models import RuleCheckResult
from rules.registry import RULES_DIR, load_rule_sets_from
from rules.schema import Rule, RuleSetFile


class UnknownRuleSet(KeyError):
    pass


def _dec(x: float | int) -> Decimal:
    return Decimal(str(x))


def _source(rs: RuleSetFile, rule: Rule) -> str:
    if rule.check == "less_than_fraction_of_oel":
        oel = rule.oel.source if rule.oel else "TODO"
        return f"{rs.id} v{rs.version} ({rs.status}); fraction: {rule.fraction_source}; OEL: {oel}"
    return f"{rs.id} v{rs.version} ({rs.status}); {rule.source}"


def _check_one(rs: RuleSetFile, rule: Rule, readings: dict) -> RuleCheckResult:
    src = _source(rs, rule)

    def result(status: str | bool, msg: str) -> RuleCheckResult:
        if isinstance(status, bool):
            status = "pass" if status else "fail"
        return RuleCheckResult(rule_id=rule.id, status=status, passed=status == "pass",
                               message=msg, threshold_source=src)

    # an unusable reading counts as "missing": there is no valid value to compare
    if rule.input not in readings or readings[rule.input] is None:
        return result("missing", f"MISSING: no {rule.input} reading. Entry not allowed without it.")
    raw = readings[rule.input]
    if isinstance(raw, bool):
        return result("missing", f"INVALID: {rule.input} reading is not a number.")
    try:
        value = _dec(raw)
    except (InvalidOperation, ValueError, TypeError):
        return result("missing", f"INVALID: {rule.input} reading '{raw}' is not a number.")
    if not value.is_finite() or (isinstance(raw, float) and math.isnan(raw)):
        return result("missing", f"INVALID: {rule.input} reading is not a finite number.")
    if value < 0 and not rule.allow_negative:
        return result("missing", f"INVALID: {rule.input} reading {raw} is negative.")

    unit = rule.unit
    if rule.check == "equals":
        limit = _dec(rule.value)
        ok = value == limit
        return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be {rule.value} {unit}.")
    if rule.check == "less_than":
        limit = _dec(rule.value)
        ok = value < limit
        return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be below {rule.value} {unit}.")
    if rule.check == "at_least":
        limit = _dec(rule.value)
        ok = value >= limit
        return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be at least {rule.value:g} {unit}.")
    if rule.check == "at_most":
        ok = value <= _dec(rule.value)
        return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be at most {rule.value:g} {unit}.")
    if rule.check == "greater_than":
        ok = value > _dec(rule.value)
        return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be more than {rule.value:g} {unit}.")
    # less_than_fraction_of_oel
    if rule.oel is None or rule.oel.value is None:
        return result("not_configured", f"NOT CONFIGURED: no approved exposure limit for {rule.input} yet. "
                             "Entry not allowed until the rule set names one.")
    limit = _dec(rule.fraction) * _dec(rule.oel.value)
    ok = value < limit
    return result(ok, f"{rule.input} {raw} {unit}: {'OK' if ok else 'FAIL'}, must be below "
                      f"{limit.normalize():f} {unit} ({rule.fraction:g} x OEL {rule.oel.value:g}).")


def check_rules(rule_set: str, readings: dict[str, float], *,
                rules_dir: Path = RULES_DIR) -> list[RuleCheckResult]:
    """One result per rule in the set, in file order. Unknown rule set raises."""
    sets = load_rule_sets_from(rules_dir)
    if rule_set not in sets:
        raise UnknownRuleSet(rule_set)
    rs = sets[rule_set]
    return [_check_one(rs, rule, readings) for rule in rs.rules]


def all_passed(results: list[RuleCheckResult]) -> bool:
    return bool(results) and all(r.passed for r in results)
