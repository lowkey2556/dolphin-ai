"""Company role settings: the roles that exist and who approves what.

Read from rules/policy/roles.yaml, so a company changes approvers by editing
that file. Agent configs name a policy (e.g. "entry_permit_authorise"); the
approval block and the builder ask approvers_for() which roles that means.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from rules.registry import RULES_DIR

ROLES_FILE = RULES_DIR / "policy" / "roles.yaml"


class ApprovalPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str
    roles: list[str] | None = None                       # the same roles whatever the space
    by_space_type: dict[str, list[str]] | None = None    # e.g. deck -> chief_officer
    validity_rule_set: str | None = None   # what this approves expires: the config must check
                                           # this rule set before issue and again during the work

    @model_validator(mode="after")
    def _one_way(self) -> "ApprovalPolicy":
        if (self.roles is None) == (self.by_space_type is None):
            raise ValueError("give exactly one of roles or by_space_type")
        lists = [self.roles] if self.roles is not None else list(self.by_space_type.values())
        if not lists or any(not r for r in lists):
            raise ValueError("an approval needs at least one role")
        return self


class RoleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    status: Literal["draft", "approved"]
    approved_by: str | None
    roles: list[str]
    agents_need_approval: bool = True    # False: saved agents are usable straight away
    approvals: dict[str, ApprovalPolicy]

    @model_validator(mode="after")
    def _known_roles(self) -> "RoleSettings":
        for name, p in self.approvals.items():
            used = set(p.roles or []).union(*(p.by_space_type or {}).values())
            unknown = used - set(self.roles)
            if unknown:
                raise ValueError(f"approval '{name}' uses unknown roles {sorted(unknown)}")
        return self


class NoApprovers(LookupError):
    """The policy needs a space type that wasn't given or isn't listed."""


@lru_cache
def load_role_settings(path: Path = ROLES_FILE) -> RoleSettings:
    return RoleSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def publish_needs_approval(settings: RoleSettings | None = None) -> bool:
    """True if safety-critical agents wait for the agent_publish approvers before anyone runs them."""
    return (settings or load_role_settings()).agents_need_approval


def approvers_for(policy: str, space_type: str | None = None,
                  settings: RoleSettings | None = None) -> list[str]:
    """Roles that may approve under this policy. Raises KeyError for an unknown policy."""
    p = (settings or load_role_settings()).approvals[policy]
    if p.roles is not None:
        return list(p.roles)
    if space_type not in p.by_space_type:
        raise NoApprovers(f"'{policy}' needs a space type: one of {sorted(p.by_space_type)}")
    return list(p.by_space_type[space_type])
