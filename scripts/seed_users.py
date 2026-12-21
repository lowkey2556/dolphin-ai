"""Create the dev/test users from configs/dev_users.yaml.

DEV ONLY: those passwords are test values committed on purpose. Never seed
them on a ship; real accounts come from the company (Keycloak later).
Run:  python scripts/seed_users.py
"""

from pathlib import Path

import yaml

from records.auth import create_user
from records.db import init_db

USERS = Path(__file__).resolve().parents[1] / "configs" / "dev_users.yaml"

if __name__ == "__main__":
    init_db()
    for u in yaml.safe_load(USERS.read_text(encoding="utf-8"))["users"]:
        user = create_user(u["username"], u["password"], u["roles"], pin=u.get("pin"))
        print(f"seeded {user.username} {user.roles}")
