from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import RuleSet, User
from app.security import current_user, require_roles
from app.services.revenue import MODULE, active_rule_set, save_rule_set
from recon_core.revenue.stage1 import Logic
from recon_core.rules import OPERATORS
from recon_core.sources.revenue import RULE_FIELDS

router = APIRouter(prefix="/api/revenue/rules", tags=["revenue rules"])


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    field: str
    operator: str
    values: list[str] = Field(min_length=1)
    enabled: bool = True


class RuleSetIn(BaseModel):
    rules: list[RuleIn]
    note: str = Field("", max_length=500)


def _view(rule_set: RuleSet) -> dict:
    return {"id": rule_set.id, "version": rule_set.version, "rules": rule_set.rules, "note": rule_set.note,
            "created_at": rule_set.created_at.isoformat() if rule_set.created_at else None}


@router.get("")
def get_rules(db: Session = Depends(get_db), user: User = Depends(current_user)):
    history = db.scalars(select(RuleSet).where(RuleSet.module == MODULE).order_by(RuleSet.version.desc()).limit(20))
    logic = Logic()
    always = [
        {"name": "Brand Placement", "text": "When Comm / Commercial type Name or Deal type Name contains \"Brand "
         "Placement\" and Net Amount is 0, the ER Net Amount is used instead (both OBR and EMSIS)."},
        {"name": "Duration", "text": "Duration is compared only on rows priced " + " or ".join(
            f"\"{t}\"" for t in logic.duration_rate_types) + ". CPM and CPV rows carry impressions and views, "
         "not seconds, so their duration is not compared."},
    ]
    return {"active": _view(active_rule_set(db)), "fields": RULE_FIELDS, "operators": OPERATORS,
            "history": [_view(r) for r in history], "always_applied": always}


@router.put("")
def put_rules(body: RuleSetIn, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    names = [r.name.strip() for r in body.rules]
    if len(set(names)) != len(names):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Rule names must be unique")
    for r in body.rules:
        if r.field not in RULE_FIELDS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown field {r.field!r}")
        if r.operator not in OPERATORS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown operator {r.operator!r}")
        if not any(v.strip() for v in r.values):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Rule {r.name!r} needs at least one value")
    items = [{**r.model_dump(), "name": r.name.strip(), "values": [v.strip() for v in r.values if v.strip()]}
             for r in body.rules]
    return _view(save_rule_set(db, user, items, body.note.strip()))
