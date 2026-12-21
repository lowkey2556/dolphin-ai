"""Simple JWT logins with roles (plan: Keycloak later).

Passwords are hashed with scrypt (stdlib). Tokens are HS256 JWTs signed with
JWT_SECRET and expire after JWT_HOURS (default 8, one entry-permit length).
"""

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pydantic import BaseModel

from records.db import connect
from rules.roles import load_role_settings

# Which of these approve safety-critical agents and entry permits is an open
# question in the build plan (blocks M2).

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


class User(BaseModel):
    id: int
    username: str
    roles: list[str]


class AuthError(Exception):
    pass


def jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET")
    if not secret or len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters")
    return secret


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, key_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    key = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), **_SCRYPT)
    return hmac.compare_digest(key, base64.b64decode(key_b64))


def _check_roles(roles: list[str]) -> None:
    unknown = set(roles) - set(load_role_settings().roles)   # roles come from the company settings
    if unknown:
        raise ValueError(f"unknown roles: {sorted(unknown)}")


def create_user(username: str, password: str, roles: list[str], pin: str | None = None) -> User:
    _check_roles(roles)
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO users (username, password_hash, roles) VALUES (%s, %s, %s)"
            " ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash,"
            " roles = EXCLUDED.roles RETURNING id, username, roles",
            (username, hash_password(password), roles)).fetchone()
        if pin is not None:
            from records.second_factor import set_pin
            set_pin(row["id"], pin, conn)
    return User(**row)


def set_roles(conn, username: str, roles: list[str]) -> tuple[User, list[str]] | None:
    """Replace a user's roles inside the caller's transaction. Returns (user now, roles before)."""
    _check_roles(roles)
    row = conn.execute("SELECT id, roles FROM users WHERE username = %s FOR UPDATE", (username,)).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE users SET roles = %s WHERE id = %s", (roles, row["id"]))
    return User(id=row["id"], username=username, roles=roles), row["roles"]


def find_user(conn, username: str) -> User | None:
    row = conn.execute("SELECT id, username, roles FROM users WHERE username = %s", (username,)).fetchone()
    return User(**row) if row else None


def authenticate(username: str, password: str) -> User:
    with connect() as conn:
        row = conn.execute("SELECT id, username, roles, password_hash, active FROM users"
                           " WHERE username = %s", (username,)).fetchone()
    # Same error for unknown user, wrong password and inactive user.
    if not row or not row["active"] or not verify_password(password, row["password_hash"]):
        raise AuthError("invalid username or password")
    return User(id=row["id"], username=row["username"], roles=row["roles"])


def create_token(user: User, hours: float | None = None) -> str:
    hours = hours if hours is not None else float(os.environ.get("JWT_HOURS", "8"))
    now = datetime.now(timezone.utc)
    claims = {"sub": str(user.id), "username": user.username, "roles": user.roles,
              "iat": now, "exp": now + timedelta(hours=hours)}
    return jwt.encode(claims, jwt_secret(), algorithm="HS256")


def decode_token(token: str) -> User:
    try:
        claims = jwt.decode(token, jwt_secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError as exc:
        raise AuthError(f"invalid token: {exc.__class__.__name__}") from exc
    return User(id=int(claims["sub"]), username=claims["username"], roles=claims["roles"])
