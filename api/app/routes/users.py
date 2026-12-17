from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import require_superadmin
from app.services import accounts

# Super admins manage everyone's account: add people, change role, name or username, set a password, disable.
router = APIRouter(prefix="/api/users", tags=["users"])


class NewUser(BaseModel):
    username: str
    display_name: str
    role: str
    password: str


class UserChange(BaseModel):
    username: str | None = None
    display_name: str | None = None
    role: str | None = None
    active: bool | None = None


class NewPassword(BaseModel):
    password: str


def _user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


@router.get("")
def list_users(db: Session = Depends(get_db), admin: User = Depends(require_superadmin)):
    last = accounts.last_sign_ins(db)
    users = db.scalars(select(User).order_by(User.active.desc(), User.display_name)).all()
    return [accounts.view(u, last.get(u.id)) for u in users]


@router.post("")
def add_user(body: NewUser, db: Session = Depends(get_db), admin: User = Depends(require_superadmin)):
    user = accounts.create(db, admin, body.username, body.display_name, body.role, body.password)
    db.commit()
    return accounts.view(user)


@router.patch("/{user_id}")
def change_user(user_id: int, body: UserChange, db: Session = Depends(get_db), admin: User = Depends(require_superadmin)):
    user = accounts.update(db, admin, _user(db, user_id), username=body.username, display_name=body.display_name,
                           role=body.role, active=body.active)
    db.commit()
    return accounts.view(user, accounts.last_sign_ins(db).get(user.id))


@router.put("/{user_id}/password")
def set_password(user_id: int, body: NewPassword, db: Session = Depends(get_db), admin: User = Depends(require_superadmin)):
    user = _user(db, user_id)
    accounts.set_password(db, admin, user, body.password)
    db.commit()
    return accounts.view(user, accounts.last_sign_ins(db).get(user.id))
