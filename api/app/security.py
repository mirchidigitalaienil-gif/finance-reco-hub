"""Development login with roles. At deployment this is replaced by Keycloak / Active Directory
(OIDC); routes only depend on `current_user` and `require_roles`, so they stay unchanged."""

import base64
import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import FULL_ACCESS, SUPERADMIN, User

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=_N, r=_R, p=_P)
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


# Someone whose password an admin set may only do this until they choose their own.
PASSWORD_CHANGE_PATHS = ("/api/auth/me", "/api/auth/password")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("uid")
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in")
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Choose a new password first")
    return user


def require_roles(*roles: str):
    """Allow the listed roles; admins and super admins are always allowed."""

    def check(user: User = Depends(current_user)) -> User:
        if user.role not in FULL_ACCESS and user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This needs the {' or '.join(roles)} role")
        return user

    return check


def require_superadmin(user: User = Depends(current_user)) -> User:
    """Accounts (the Users page): super admins only, not ordinary admins."""
    if user.role != SUPERADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a super admin manages users")
    return user
