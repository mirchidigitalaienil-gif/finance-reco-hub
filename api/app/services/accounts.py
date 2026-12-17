"""Sign-in accounts: the rules shared by the Users screen (admins) and `python -m app.users` (server).

- Usernames are kept in lower case and compared in lower case (an email address works as a username).
- Passwords have at least 10 characters. When an admin sets someone's password, that person must
  choose their own at the next sign-in, so nobody keeps knowing another person's password.
- Only super admins manage accounts. There is always at least one active super admin, and a super
  admin cannot disable or demote themselves.
- Every change is written to the audit log.
"""

import re

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.models import ROLES, SUPERADMIN, AuditLog, User
from app.security import hash_password, verify_password

MIN_PASSWORD = 10
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._@-]{1,63}$")


def _bad(message: str, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> HTTPException:
    return HTTPException(code, message)


def clean_username(raw: str) -> str:
    username = raw.strip().lower()
    if not USERNAME.match(username):
        raise _bad("Username: 2 to 64 letters, digits, dots, dashes, underscores or @ (an email address works)")
    return username


def check_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise _bad(f"The password must have at least {MIN_PASSWORD} characters")
    return password


def _check_role(role: str) -> str:
    if role not in ROLES:
        raise _bad(f"Role must be one of {', '.join(ROLES)}")
    return role


def find(db: Session, username: str) -> User | None:
    return db.scalars(select(User).where(func.lower(User.username) == username.strip().lower())).first()


def _taken(db: Session, username: str, other_than: int | None = None) -> None:
    user = find(db, username)
    if user is not None and user.id != other_than:
        raise _bad(f"The username {username} is already used", status.HTTP_409_CONFLICT)


def _active_superadmins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == SUPERADMIN, User.active.is_(True))) or 0


def create(db: Session, actor: User | None, username: str, display_name: str, role: str, password: str) -> User:
    username, name = clean_username(username), display_name.strip()
    if not name:
        raise _bad("Enter the person's name")
    _taken(db, username)
    user = User(username=username, display_name=name, role=_check_role(role),
                password_hash=hash_password(check_password(password)), must_change_password=actor is not None)
    db.add(user)
    db.flush()
    audit.record(db, actor, "user_created", "user", user.id, username=username, role=user.role)
    return user


def update(db: Session, actor: User | None, user: User, *, username: str | None = None, display_name: str | None = None,
           role: str | None = None, active: bool | None = None) -> User:
    before = {"username": user.username, "display_name": user.display_name, "role": user.role, "active": user.active}
    if username is not None:
        username = clean_username(username)
        _taken(db, username, other_than=user.id)
        user.username = username
    if display_name is not None:
        if not display_name.strip():
            raise _bad("Enter the person's name")
        user.display_name = display_name.strip()
    if role is not None:
        user.role = _check_role(role)
    if active is not None:
        user.active = active
    losing_super = before["role"] == SUPERADMIN and before["active"] and not (user.role == SUPERADMIN and user.active)
    if losing_super and actor is not None and actor.id == user.id:
        raise _bad("You cannot remove your own super admin role or disable yourself; ask another super admin",
                   status.HTTP_409_CONFLICT)
    if losing_super:
        db.flush()
        if _active_superadmins(db) == 0:
            raise _bad("This is the last active super admin; make someone else super admin first", status.HTTP_409_CONFLICT)
    after = {"username": user.username, "display_name": user.display_name, "role": user.role, "active": user.active}
    changed = {k: {"before": before[k], "after": after[k]} for k in after if before[k] != after[k]}
    if changed:
        audit.record(db, actor, "user_changed", "user", user.id, **changed)
    return user


def set_password(db: Session, actor: User | None, user: User, password: str) -> None:
    """An admin (or IT on the server) sets the password; the person replaces it at the next sign-in."""
    user.password_hash = hash_password(check_password(password))
    user.must_change_password = actor is not None and actor.id != user.id
    audit.record(db, actor, "user_password_set", "user", user.id, username=user.username)


def change_own_password(db: Session, user: User, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise _bad("Your current password is not right", status.HTTP_403_FORBIDDEN)
    if current == new:
        raise _bad("Choose a password different from the current one")
    user.password_hash = hash_password(check_password(new))
    user.must_change_password = False
    audit.record(db, user, "password_changed", "user", user.id)


def last_sign_ins(db: Session) -> dict[int, str]:
    rows = db.execute(select(AuditLog.entity_id, func.max(AuditLog.at))
                      .where(AuditLog.action == "login", AuditLog.entity == "user").group_by(AuditLog.entity_id))
    return {int(uid): at.isoformat() for uid, at in rows if uid.isdigit()}


def view(user: User, last_sign_in: str | None = None) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "role": user.role,
            "active": user.active, "must_change_password": user.must_change_password, "last_sign_in": last_sign_in}
