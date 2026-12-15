"""Shape of an approved rule-set file (rules/*.yaml). Person A owns this.

Loading validates the file; it does not evaluate readings (that is check_rules, M1).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


class OEL(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: float | None       # None until an exposure-limit source is chosen
    basis: str | None
    source: str


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    input: str
    unit: str
    check: Literal["equals", "less_than", "at_least", "at_most", "greater_than", "less_than_fraction_of_oel"]
    value: float | None = None
    source: str | None = None
    fraction: float | None = None
    fraction_source: str | None = None
    oel: OEL | None = None
    allow_negative: bool = False   # e.g. days left on a calibration: below 0 means overdue, not invalid

    @model_validator(mode="after")
    def every_value_has_a_source(self) -> "Rule":
        if self.check in ("equals", "less_than", "at_least", "at_most", "greater_than"):
            if self.value is None or not self.source:
                raise ValueError(f"rule {self.id}: '{self.check}' needs value and source")
        else:
            if self.fraction is None or not self.fraction_source or self.oel is None:
                raise ValueError(f"rule {self.id}: needs fraction, fraction_source and oel")
            if self.oel.value is not None and self.oel.source.strip().upper().startswith("TODO"):
                raise ValueError(f"rule {self.id}: OEL value given without a named source")
        return self

    @property
    def is_complete(self) -> bool:
        """False while any value is still TODO (e.g. OEL not chosen)."""
        if self.check == "less_than_fraction_of_oel":
            return self.oel is not None and self.oel.value is not None
        return True


class RuleSetFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    status: Literal["draft", "approved"]
    approved_by: str | None
    description: str
    source_document: str
    inputs: list[str]
    missing_reading: Literal["fail"]
    rules: list[Rule]

    @model_validator(mode="after")
    def consistent(self) -> "RuleSetFile":
        rule_inputs = {r.input for r in self.rules}
        if rule_inputs != set(self.inputs):
            raise ValueError(f"{self.id}: inputs {self.inputs} do not match rule inputs {sorted(rule_inputs)}")
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError(f"{self.id}: duplicate rule ids")
        if self.status == "approved":
            if not self.approved_by:
                raise ValueError(f"{self.id}: approved rule set needs approved_by")
            incomplete = [r.id for r in self.rules if not r.is_complete]
            if incomplete:
                raise ValueError(f"{self.id}: cannot be approved with TODO values: {incomplete}")
        return self
