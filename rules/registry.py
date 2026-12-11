"""Rule-set registry: Person A's implementation of contracts.list_rule_sets."""

from functools import lru_cache
from pathlib import Path

import yaml

from contracts.models import RuleSetSpec
from rules.schema import RuleSetFile

RULES_DIR = Path(__file__).parent


@lru_cache
def load_rule_sets_from(rules_dir: Path) -> dict[str, RuleSetFile]:
    sets: dict[str, RuleSetFile] = {}
    for path in sorted(Path(rules_dir).glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        rule_set = RuleSetFile.model_validate(data)
        if rule_set.id != path.stem:
            raise ValueError(f"{path.name}: id '{rule_set.id}' must match the file name")
        sets[rule_set.id] = rule_set
    return sets


def load_rule_sets() -> dict[str, RuleSetFile]:
    return load_rule_sets_from(RULES_DIR)


def list_rule_sets() -> list[RuleSetSpec]:
    return [
        RuleSetSpec(
            id=rs.id,
            description=rs.description.strip(),
            inputs=list(rs.inputs),
            status=rs.status,
            approved_by=rs.approved_by,
            version=rs.version,
        )
        for rs in load_rule_sets().values()
    ]
