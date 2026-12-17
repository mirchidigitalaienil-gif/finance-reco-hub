"""Bank statement layouts: recognise a statement's format, or let a maker map a new one once."""

import re
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.models import StatementLayout, Upload, User
from recon_core.bank.detect import Detection, detect, draft_layout
from recon_core.bank.layouts import BUILTIN_LAYOUTS, ROLES, Layout, recognise
from recon_core.bank.loaders import BankStatement, load_statement
from recon_core.io.xlsx_reader import ReadProblem, read_grid
from recon_core.sources.base import Problem

PREVIEW_LINES = 15


def ensure_builtin(db: Session) -> None:
    """The layouts the Hub ships with (HDFC) exist as version 1."""
    have = set(db.scalars(select(StatementLayout.code).where(StatementLayout.code.in_(BUILTIN_LAYOUTS))))
    for code, layout in BUILTIN_LAYOUTS.items():
        if code not in have:
            db.add(StatementLayout(code=code, version=1, name=layout.name, bank=layout.bank, layout=layout.to_json(),
                                   active=True, note="Built in"))
    db.flush()


def current_layouts(db: Session, active_only: bool = False) -> list[StatementLayout]:
    """Latest version of every layout."""
    ensure_builtin(db)
    latest = select(StatementLayout.code, func.max(StatementLayout.version).label("v")).group_by(StatementLayout.code)
    latest = latest.subquery()
    query = select(StatementLayout).join(
        latest, (StatementLayout.code == latest.c.code) & (StatementLayout.version == latest.c.v))
    if active_only:
        query = query.where(StatementLayout.active.is_(True))
    return list(db.scalars(query.order_by(StatementLayout.bank, StatementLayout.name)))


def builtin_row(db: Session, code: str) -> StatementLayout:
    ensure_builtin(db)
    return db.scalars(select(StatementLayout).where(StatementLayout.code == code)
                      .order_by(StatementLayout.version.desc()).limit(1)).one()


def layout_of(row: StatementLayout) -> Layout:
    return Layout.from_json(row.layout)


@dataclass
class StatementRead:
    problems: list[Problem]
    summary: dict
    layout_id: int | None


def _summary(statement: BankStatement | None) -> dict:
    if statement is None:  # layout not known yet: nothing counted until a maker maps the columns
        return {"rows": 0, "month": "", "net_paise": 0, "duration_x100": 0}
    return statement.summary()


def read_statement(db: Session, path: Path) -> StatementRead:
    """Recognise the file's layout and read it; an unknown layout is stored for mapping (after making sure
    it looks like a statement at all)."""
    grid = read_grid(path)
    found = recognise(grid, [(row.id, layout_of(row)) for row in current_layouts(db, active_only=True)])
    if found is None:
        detect(grid)  # raises ReadProblem when no date / narration / amount headings exist
        return StatementRead([], _summary(None), None)
    layout_id, layout = found
    statement = load_statement(path, layout, grid)
    return StatementRead(statement.problems, _summary(statement), layout_id)


def read_with(db: Session, path: Path, code: str) -> StatementRead:
    """Read with one named layout (legacy 'hdfc' uploads)."""
    row = builtin_row(db, code)
    statement = load_statement(path, layout_of(row))
    return StatementRead(statement.problems, _summary(statement), row.id)


# ---------- mapping a new layout ----------

def detection(path: Path) -> Detection:
    try:
        return detect(read_grid(path))
    except ReadProblem as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def build(path: Path, columns: dict[str, int], name: str, bank: str, invert_sign: bool) -> tuple[Layout, BankStatement]:
    """The layout a maker chose, tried on the uploaded file (nothing is saved)."""
    unknown = sorted(set(columns) - set(ROLES))
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown fields: {', '.join(unknown)}")
    found = detection(path)
    try:
        layout = draft_layout(found, columns, name or "New layout", bank or "Bank", invert_sign)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    issues = layout.problems()
    if issues:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"message": "The column choice is not complete",
                                                          "problems": [{"level": "error", "message": m} for m in issues]})
    try:
        statement = load_statement(path, layout)
    except ReadProblem as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return statement.layout, statement


def preview_view(layout: Layout, statement: BankStatement) -> dict:
    lines = statement.lines
    return {
        "layout": layout.to_json(),
        "ok": not any(p.level == "error" for p in statement.problems),
        "problems": [{"level": p.level, "message": p.message} for p in statement.problems],
        "rows": len(lines), "month": statement.month,
        "credits_paise": sum(l["amount"] for l in lines if l["amount"] > 0),
        "debits_paise": sum(l["amount"] for l in lines if l["amount"] < 0),
        "opening_paise": statement.opening_paise, "closing_paise": statement.closing_paise,
        "lines": [{k: l[k] for k in ("excel_row", "date", "value_date", "description", "reference", "amount")}
                  for l in lines[:PREVIEW_LINES]],
    }


def _code(db: Session, bank: str, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", f"{bank} {name}".lower()).strip("-")[:56] or "layout"
    taken = set(db.scalars(select(StatementLayout.code).where(StatementLayout.code.like(f"{base}%"))))
    code, n = base, 2
    while code in taken:
        code, n = f"{base}-{n}", n + 1
    return code


def save(db: Session, user: User, upload: Upload, path: Path, columns: dict[str, int], name: str, bank: str,
         invert_sign: bool) -> StatementLayout:
    """Save a checked layout and read the upload with it. Refused while the file does not prove itself."""
    if not name.strip() or not bank.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give the layout a name and the bank")
    layout, statement = build(path, columns, name, bank, invert_sign)
    errors = [p for p in statement.problems if p.level == "error"]
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {
            "message": "The file does not check out with these columns, so the layout was not saved",
            "problems": [{"level": p.level, "message": p.message} for p in statement.problems]})
    row = StatementLayout(code=_code(db, layout.bank, layout.name), version=1, name=layout.name, bank=layout.bank,
                          layout=layout.to_json(), active=True, note=f"Mapped from {upload.file_name}",
                          created_by=user.id)
    db.add(row)
    db.flush()
    summary = statement.summary()
    upload.layout_id, upload.rows, upload.month = row.id, summary["rows"], summary["month"] or None
    upload.net_paise = summary["net_paise"]
    upload.problems = [{"level": p.level, "message": p.message} for p in statement.problems]
    audit.record(db, user, "statement_layout_created", "statement_layout", row.id, code=row.code, name=row.name,
                 bank=row.bank, layout=row.layout, upload=upload.id, file_name=upload.file_name)
    db.commit()
    return row


def update(db: Session, user: User, code: str, name: str | None, bank: str | None, active: bool | None,
           note: str) -> StatementLayout:
    """Rename or retire a layout: a new version, so earlier runs keep pointing at what they used."""
    rows = [r for r in current_layouts(db) if r.code == code]
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such statement layout")
    old = rows[0]
    layout = layout_of(old).with_(name=(name or old.name).strip(), bank=(bank or old.bank).strip())
    new = StatementLayout(code=old.code, version=old.version + 1, name=layout.name, bank=layout.bank,
                          layout=layout.to_json(), active=old.active if active is None else active, note=note,
                          created_by=user.id)
    db.add(new)
    db.flush()
    audit.record(db, user, "statement_layout_changed", "statement_layout", new.id, code=code,
                 before={"name": old.name, "bank": old.bank, "active": old.active},
                 after={"name": new.name, "bank": new.bank, "active": new.active}, note=note)
    db.commit()
    return new
