"""The enclosed space entry agent with the optional permit sign-off put back in.

The agent we ship has no sign-off. A company can still add one, so the approval step,
its PIN and its log stay tested with this version.
"""

from pathlib import Path

import yaml

from contracts.models import AgentConfig

CONFIG_FILE = Path(__file__).parents[1] / "configs" / "ese_entry_m1.yaml"
APPROVAL = {"id": "permit_approval", "block": "approval", "wait": {"for_event": "approval"},
            "settings": {"policy": "entry_permit_sign_off", "space_type_from": "space_details",
                         "subject": "Enclosed space entry permit"},
            "next": {"pass": "permit_record", "fail": "fix_permit"}}


def ese_with_sign_off() -> AgentConfig:
    data = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    steps = {s["id"]: s for s in data["steps"]}
    steps["permit_validity"]["next"]["pass"] = "permit_approval"
    steps["permit_in_date"]["settings"]["permit_from"] = "permit_approval"
    data["steps"].append(APPROVAL)
    return AgentConfig.model_validate(data)
