from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import AuditLog, User
from app.security import current_user, verify_password
from app.services import accounts

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_FAILURES = 5  # wrong passwords for one username ...
LOCKOUT_WINDOW = timedelta(minutes=15)  # ... within this window lock that username until they age out


class Login(BaseModel):
    username: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


def user_view(user: User) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "role": user.role,
            "must_change_password": user.must_change_password}


def _recent_failures(db: Session, username: str) -> int:
    since = datetime.now(timezone.utc) - LOCKOUT_WINDOW
    return db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "login_failed", AuditLog.entity_id == username, AuditLog.at > since)) or 0


@router.post("/login")
def login(body: Login, request: Request, db: Session = Depends(get_db)):
    username = body.username.strip().lower()[:64]  # usernames are case-insensitive
    if _recent_failures(db, username) >= MAX_FAILURES:  # slows password guessing; the audit log is the counter
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many wrong passwords for {username}. Try again in {LOCKOUT_WINDOW.seconds // 60} minutes.")
    user = accounts.find(db, username)
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        audit.record(db, None, "login_failed", "user", username)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    request.session.clear()
    request.session["uid"] = user.id
    audit.record(db, user, "login", "user", user.id)
    db.commit()
    return user_view(user)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_view(user)


@router.put("/password")
def change_password(body: PasswordChange, db: Session = Depends(get_db), user: User = Depends(current_user)):
    accounts.change_own_password(db, user, body.current_password, body.new_password)
    db.commit()
    return user_view(user)
