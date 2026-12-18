"""Second factor for senior roles: a personal PIN, checked on this ship's own server.

Officers, masters and admins confirm safety decisions (agent approvals,
permit sign-offs, escalation acknowledgements, role changes) with a PIN set
per account. The PIN is stored as a scrypt hash, like the password, and is
checked against the local database only, so it works with no network.

Brute force: after MAX_FAILURES wrong PINs in a row the PIN is locked for
LOCK_MINUTES. A correct PIN resets the count.

A card tap can be added later as another method in METHODS: a function that
takes the user's database row and the proof the client sent, and says whether
it matches. The API and the approval log already record which method was used.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Callable

from pydantic import BaseModel

from records.auth import User, hash_password, verify_password
from records.db import connect

SENIOR_ROLES = ("officer", "master", "admin")
MAX_FAILURES = 5
LOCK_MINUTES = 15
_PIN_FORMAT = re.compile(r"\d{4,8}")


class SecondFactorError(Exception):
    """status is the HTTP status the API should answer with (403, not 401: the login itself is fine)."""

    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


class Proof(BaseModel):
    method: str          # "pin" today; "card" later
    value: str


def is_senior(roles: list[str]) -> bool:
    return bool(set(roles) & set(SENIOR_ROLES))


def check_pin_format(pin: str) -> None:
    if not _PIN_FORMAT.fullmatch(pin or ""):
        raise ValueError("a PIN is 4 to 8 digits")


def set_pin(user_id: int, pin: str, conn=None) -> None:
    check_pin_format(pin)
    sql = ("UPDATE users SET pin_hash = %s, pin_failures = 0, pin_locked_until = NULL WHERE id = %s")
    if conn is not None:
        conn.execute(sql, (hash_password(pin), user_id))
        return
    with connect() as c:
        c.execute(sql, (hash_password(pin), user_id))


def clear_pin(user_id: int, conn) -> None:
    conn.execute("UPDATE users SET pin_hash = NULL, pin_failures = 0, pin_locked_until = NULL"
                 " WHERE id = %s", (user_id,))


def _pin_matches(row: dict, value: str) -> bool:
    return bool(row["pin_hash"]) and verify_password(value, row["pin_hash"])


# method name -> check(user row, value). A card reader would add "card" here.
METHODS: dict[str, Callable[[dict, str], bool]] = {"pin": _pin_matches}


def verify(user: User, proof: Proof | None) -> User:
    """Check the second factor and return the user as the database has them now.

    Roles come from the database, not the token, so a role removed since login
    can't be used for a confirmed action. Each wrong try is counted and saved
    even though the request then fails.
    """
    if proof is None or not proof.value:
        raise SecondFactorError("enter your PIN to confirm this action")
    check = METHODS.get(proof.method)
    if check is None:
        raise SecondFactorError(f"unknown second factor '{proof.method}'", 422)
    now = datetime.now(timezone.utc)
    error: SecondFactorError | None = None
    with connect() as conn:   # commits on leaving the block, so a wrong try stays counted
        row = conn.execute("SELECT id, username, roles, active, pin_hash, pin_failures, pin_locked_until"
                           " FROM users WHERE id = %s FOR UPDATE", (user.id,)).fetchone()
        if not row or not row["active"]:
            error = SecondFactorError("account is not active", 401)
        elif proof.method == "pin" and not row["pin_hash"]:
            error = SecondFactorError("set a PIN first (PUT /auth/pin) before confirming senior actions")
        elif row["pin_locked_until"] and row["pin_locked_until"] > now:
            error = SecondFactorError(f"too many wrong PINs; try again after "
                                      f"{row['pin_locked_until']:%H:%M} UTC", 429)
        elif not check(row, proof.value):
            failures = row["pin_failures"] + 1
            locked = now + timedelta(minutes=LOCK_MINUTES) if failures >= MAX_FAILURES else None
            conn.execute("UPDATE users SET pin_failures = %s, pin_locked_until = %s WHERE id = %s",
                         (0 if locked else failures, locked, user.id))
            error = (SecondFactorError(f"wrong PIN; locked for {LOCK_MINUTES} minutes", 429) if locked
                     else SecondFactorError(f"wrong PIN ({MAX_FAILURES - failures} tries left)"))
        elif row["pin_failures"]:
            conn.execute("UPDATE users SET pin_failures = 0, pin_locked_until = NULL WHERE id = %s", (user.id,))
    if error is not None:
        raise error
    return User(id=row["id"], username=row["username"], roles=row["roles"])
