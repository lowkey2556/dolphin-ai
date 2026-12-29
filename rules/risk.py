"""Risk tier of a request: plain keyword rules from rules/policy/risk_tiers.yaml, no LLM.

classify_request() says whether a request is safety-critical and which terms
made it so. validate_config() uses it on AgentConfig.purpose (the user's
request, kept as written), so a builder can't mark an enclosed-space agent
"low" just by picking harmless blocks.
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from rules.registry import RULES_DIR

RISK_FILE = RULES_DIR / "policy" / "risk_tiers.yaml"   # not in rules/*.yaml: those are rule sets


class Activity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    source: str
    terms: list[str]
    people_enter: list[str] = []      # spaces: matched after "enter", "go into", "work inside"...

    @field_validator("source")
    @classmethod
    def _has_source(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("every activity needs a source")
        return v


class RiskRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    status: Literal["draft", "approved"]
    approved_by: str | None
    activities: list[Activity]


class RiskMatch(BaseModel):
    activity: str
    term: str
    source: str


class RiskAssessment(BaseModel):
    tier: Literal["low", "safety_critical"]
    matches: list[RiskMatch]


def _normalise(text: str) -> str:
    # lower case, hyphens and punctuation to spaces, so "lock-out" matches "lock out"
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


# "enter", "go into", "climb down into", "cleaning inside"..., then the space within a few words.
_GOING_IN = (r"\b(?:(?:re ?)?enter(?:s|ed|ing)?|entry|"
             r"(?:go|goes|going|gone|get|gets|getting|climb\w*|send\w*|step\w*|crawl\w*|work\w*|clean\w*|inspect\w*|"
             r"people|person|someone|crew|men|man)(?: \w+){0,3} (?:in|into|inside))"
             # "enter the readings for the tank" is typing, not going in
             r"(?: (?!readings?|values?|levels?|numbers?|results?|data|details)\w+){0,4} ")


def _people_enter(activity: "Activity", norm: str) -> list[str]:
    return [space for space in activity.people_enter
            if re.search(rf"{_GOING_IN}{re.escape(_normalise(space))}s?\b", norm)]


@lru_cache
def load_risk_rules(path: Path = RISK_FILE) -> RiskRules:
    return RiskRules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def classify_request(text: str, rules: RiskRules | None = None) -> RiskAssessment:
    rules = rules or load_risk_rules()
    norm = _normalise(text)
    matches = [
        RiskMatch(activity=a.id, term=t, source=a.source)
        for a in rules.activities for t in a.terms
        if re.search(rf"\b{re.escape(_normalise(t))}s?\b", norm)
    ]
    seen = {m.activity for m in matches}
    matches += [RiskMatch(activity=a.id, term=f"a person inside: {s}", source=a.source)
                for a in rules.activities if a.id not in seen for s in _people_enter(a, norm)]
    return RiskAssessment(tier="safety_critical" if matches else "low", matches=matches)
