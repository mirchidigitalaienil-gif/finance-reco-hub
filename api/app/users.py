"""Manage sign-in accounts on a server: python -m app.users <command>

  list                                        everyone, with role and whether they can sign in
  add USERNAME --name "Full Name" --role R    R is maker, checker, admin or superadmin; asks for the password twice
  passwd USERNAME                             set a new password (asks twice)
  role USERNAME R                             change the role
  rename USERNAME NEW_USERNAME                change the username (e.g. to an email address)
  disable USERNAME / enable USERNAME          stop or allow sign-in; the person's history stays

Super admins do the same on the Users screen of the app; this is for the first super admin and for emergencies.
Passwords are typed at a hidden prompt, never given on the command line (they would stay in the shell
history). The rules (lower-case usernames, 10+ character passwords, always one active super admin) and the
audit log entries are those of app.services.accounts.
"""

import argparse
import getpass
import sys

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import _session_factory
from app.models import ROLES, User
from app.services import accounts

MIN_PASSWORD = accounts.MIN_PASSWORD


def ask_password(prompt=getpass.getpass) -> str:
    password = prompt("Password: ")
    if len(password) < MIN_PASSWORD:
        raise SystemExit(f"The password must have at least {MIN_PASSWORD} characters")
    if prompt("Same password again: ") != password:
        raise SystemExit("The two passwords differ; nothing changed")
    return password


def _find(db: Session, username: str) -> User:
    user = accounts.find(db, username)
    if user is None:
        raise SystemExit(f"No user {username!r} (see: python -m app.users list)")
    return user


def _do(db: Session, args: argparse.Namespace, password_prompt) -> str:
    if args.command == "list":
        users = db.scalars(select(User).order_by(User.role, User.username)).all()
        return "\n".join(f"{u.username:<32} {u.role:<8} {'active' if u.active else 'disabled':<9} {u.display_name}"
                         for u in users) or "No users yet"
    if args.command == "add":
        if accounts.find(db, args.username):
            raise SystemExit(f"{args.username!r} already exists; use passwd or enable")
        user = accounts.create(db, None, args.username, args.name, args.role, password_prompt())
        return f"Added {user.username} ({user.role})"
    user = _find(db, args.username)
    if args.command == "passwd":
        accounts.set_password(db, None, user, password_prompt())
        return f"New password set for {user.username}"
    if args.command == "role":
        accounts.update(db, None, user, role=args.role)
        return f"{user.username} is now {user.role}"
    if args.command == "rename":
        old = user.username
        accounts.update(db, None, user, username=args.new_username)
        return f"Renamed {old} -> {user.username}"
    accounts.update(db, None, user, active=args.command == "enable")
    return f"{user.username} {'can' if user.active else 'can no longer'} sign in"


def run(db: Session, args: argparse.Namespace, password_prompt=ask_password) -> str:
    try:
        message = _do(db, args, password_prompt)
    except HTTPException as e:  # the shared rules speak HTTP; here they are plain messages
        db.rollback()
        raise SystemExit(e.detail) from None
    db.commit()
    return message


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.users", description="Manage Finance Reco Hub sign-in accounts")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    add = sub.add_parser("add")
    add.add_argument("username")
    add.add_argument("--name", required=True, help='full name shown in the app, e.g. "Adya Thakur"')
    add.add_argument("--role", required=True, choices=ROLES)
    role = sub.add_parser("role")
    role.add_argument("username")
    role.add_argument("role", choices=ROLES)
    rename = sub.add_parser("rename")
    rename.add_argument("username")
    rename.add_argument("new_username")
    for name in ("passwd", "disable", "enable"):
        sub.add_parser(name).add_argument("username")
    return p


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    get_settings()
    db = _session_factory()()
    try:
        print(run(db, args))
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1:])
