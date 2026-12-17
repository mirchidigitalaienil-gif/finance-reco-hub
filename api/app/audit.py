from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(db: Session, user: User | None, action: str, entity: str, entity_id, **details) -> None:
    """Add an audit entry to the current transaction (the caller commits)."""
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            details=details,
        )
    )
