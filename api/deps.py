"""FastAPI auth dependencies: bearer JWT -> User, and role checks."""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from records.auth import AuthError, User, decode_token

_bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "login required",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(creds.credentials)
    except AuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc),
                            headers={"WWW-Authenticate": "Bearer"}) from exc


def require_roles(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if not set(user.roles) & set(roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"needs one of roles {list(roles)}")
        return user
    return check
