"""Create local development users, or reset their passwords: python -m app.seed

Passwords come from DEV_USER_PASSWORD in api/.env (never hard-coded here). Re-run after changing it.
`python -m app.seed --rules-only` only sets up the default rules; it is what a server runs at start
(APP_ENV=production never gets the shared dev users; real accounts come from `python -m app.users`).
"""

import os
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db import _session_factory
from app.models import User
from app.security import hash_password
from app.services.revenue import active_rule_set, upgrade_default_rules

DEV_USERS = [
    ("maker1", "Maker One (Finance)", "maker"),
    ("checker1", "Checker One (Finance)", "checker"),
    ("admin1", "Admin One (IT)", "admin"),
    ("super1", "Super Admin (IT)", "superadmin"),
]


def main(rules_only: bool = False) -> None:
    settings = get_settings()
    if settings.production and not rules_only:
        raise SystemExit("APP_ENV=production: no dev users here. Run with --rules-only; add people with python -m app.users")
    password = os.environ.get("DEV_USER_PASSWORD", "")
    if not rules_only and len(password) < 8:
        raise SystemExit("Set DEV_USER_PASSWORD (8+ characters) in api/.env first")
    db = _session_factory()()
    for username, name, role in [] if rules_only else DEV_USERS:
        user = db.scalars(select(User).where(User.username == username)).first()
        if user is None:
            db.add(User(username=username, display_name=name, role=role, password_hash=hash_password(password)))
            print(f"created {username} ({role})")
        else:
            user.password_hash = hash_password(password)
            print(f"reset   {username} ({role})")
    db.commit()
    active_rule_set(db)
    upgraded = upgrade_default_rules(db)
    if upgraded:
        print(f"revenue rules: saved version {upgraded.version} ({upgraded.note})")
    db.close()


if __name__ == "__main__":
    main(rules_only="--rules-only" in sys.argv[1:])
