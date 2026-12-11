import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import BankLine, BankMatch, BankOpenItem, BankRun, RuleSet, StatementLayout, Upload, User
from app.security import current_user, require_roles
from app.services import bank as svc
from app.services import layouts
from app.services.uploads import checked_path, upload_view
from recon_core.bank.engine import LEVELS
from recon_core.bank.layouts import AMOUNT_STYLES, ROLES
from recon_core.bank.brs import age_bucket
from recon_core.bank.excel import write_bank_excel, write_register_excel
from recon_core.bank.settings import BankSettings

router = APIRouter(prefix="/api/bank", tags=["bank reco"])
MAX_PAGE = 500


class NewRun(BaseModel):
    sap_upload_id: int
    bank_upload_id: int
    account: str = Field(min_length=2, max_length=64)
    sap_opening_rupees: float | None = None
    weekly: bool = True
    # After a mismatch: take out the draft weeks from this day on and re-run their files with these
    reset_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ReplaceFile(BaseModel):
    side: str = Field(pattern="^(sap|bank)$")
    upload_id: int | None = None  # None deletes that side's file
    reset_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class CarryForward(BaseModel):
    lines: list[str] = Field(min_length=1, max_length=5000)
    comment: str = Field("", max_length=500)


class ManualMatch(BaseModel):
    gl: list[str] = []
    bank: list[str] = []
    reason: str = Field(min_length=5, max_length=500)


class Reason(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class Opening(BaseModel):
    sap_opening_rupees: float | None


class Review(BaseModel):
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class Reviews(BaseModel):
    targets: list[str] = Field(min_length=1, max_length=5000)
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class SetAside(BaseModel):
    lines: list[str] = Field(min_length=1, max_length=5000)
    reason: str = Field(min_length=5, max_length=500)


class RegisterSetAside(BaseModel):
    account: str = Field(min_length=2, max_length=64)
    items: list[int] = Field(min_length=1, max_length=5000)
    reason: str = Field(min_length=5, max_length=500)


class RegisterDecisions(BaseModel):
    account: str = Field(min_length=2, max_length=64)
    items: list[int] = Field(min_length=1, max_length=5000)
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class StateChange(BaseModel):
    comment: str = Field("", max_length=2000)


class RegisterMatch(BaseModel):
    account: str = Field(min_length=2, max_length=64)
    items: list[int] = Field(min_length=1)
    reason: str = Field(min_length=5, max_length=500)


class LayoutDraft(BaseModel):
    upload_id: int
    columns: dict[str, int]  # field -> column number in the detected header row
    invert_sign: bool = False
    name: str = Field("", max_length=128)
    bank: str = Field("", max_length=64)


class LayoutChange(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=128)
    bank: str | None = Field(None, min_length=2, max_length=64)
    active: bool | None = None
    note: str = Field("", max_length=500)


class SettingsIn(BaseModel):
    settings: dict
    note: str = Field("", max_length=500)


def _paise(rupees: float | None) -> int | None:
    return None if rupees is None else round(rupees * 100)


def _names(db: Session, *ids) -> dict[int, str]:
    wanted = {i for i in ids if i}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(wanted)))} if wanted else {}


def _run(db: Session, run_id: int) -> BankRun:
    run = db.get(BankRun, run_id)
    if run is None:
        new = svc.replaced_by(db, run_id)
        if new is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bank reco run not found")
        raise HTTPException(status.HTTP_404_NOT_FOUND, {
            "message": f"Run #{run_id} was re-run; {new.account} {new.month} is now run #{new.id}",
            "replaced_by": new.id})
    return run


def _run_view(db: Session, run: BankRun, full: bool = False) -> dict:
    names = _names(db, run.created_by, run.submitted_by, run.approved_by)
    view = {
        "id": run.id, "account": run.account, "bank": run.bank, "month": run.month, "state": run.state,
        "period_start": run.period_start, "period_end": svc.period_end(run.month),
        "weekly": run.period_start is not None, "files": len(svc.run_files(run)),
        "controls_ok": run.controls_ok, "sap_opening_paise": run.sap_opening_paise,
        "counts": run.summary["counts"], "brs": run.summary["brs"],
        "created_by": names.get(run.created_by), "created_at": run.created_at.isoformat(),
        "submitted_by": names.get(run.submitted_by),
        "submitted_at": run.submitted_at.isoformat() if run.submitted_at else None,
        "approved_by": names.get(run.approved_by),
        "approved_at": run.approved_at.isoformat() if run.approved_at else None,
        "prior_run_id": run.prior_run_id,
        "cleared_later": svc.cleared_later(db, [run.id]).get(run.id, {"lines": 0, "amount": 0}),
        "needs_look": svc.needs_look(db, [run.id]).get(run.id, 0),
    }
    if full:
        view |= {
            "summary": run.summary, "settings": run.settings, "problems": run.problems,
            "uploads": {side: upload_view(db.get(Upload, uid)) if uid else None
                        for side, uid in svc.latest_files(run).items()},
            "reviews": svc.review_progress(db, run),
        }
    return view


def _reviews(db: Session, run: BankRun, targets: list[str]) -> dict[str, dict]:
    return svc.decisions(db, run, targets) if targets else {}


def _line_view(row: BankLine, review: dict | None = None) -> dict:
    return {**row.data, "match_id": row.match_no, "level": row.level, "category": row.category, "review": review}


@router.post("/runs")
def new_run(body: NewRun, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = svc.create_run(db, user, body.sap_upload_id, body.bank_upload_id, body.account.strip(),
                         _paise(body.sap_opening_rupees), weekly=body.weekly, reset_from=body.reset_from)
    return _run_view(db, run, full=True)


@router.get("/runs")
def list_runs(account: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = select(BankRun).order_by(BankRun.id.desc()).limit(100)
    if account:
        query = query.where(BankRun.account == account)
    return [_run_view(db, r) for r in db.scalars(query)]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _run_view(db, _run(db, run_id), full=True)


@router.get("/runs/{run_id}/lines")
def list_lines(
    run_id: int,
    side: str | None = Query(None, pattern="^(sap|bank)$"),
    state: str = Query("open", pattern="^(open|set_aside|matched|all)$"),
    category: str | None = None,
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    run = _run(db, run_id)
    query = select(BankLine).where(BankLine.run_id == run_id)
    if side:
        query = query.where(BankLine.side == side)
    if state == "open":
        query = query.where(BankLine.match_no.is_(None), ~BankLine.category.like("Set aside:%"))
    elif state == "set_aside":
        query = query.where(BankLine.match_no.is_(None), BankLine.category.like("Set aside:%"))
    elif state == "matched":
        query = query.where(BankLine.match_no.is_not(None))
    if category:
        query = query.where(BankLine.category == category)
    if q.strip():
        query = query.where(_search_filter(q))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(BankLine.side, BankLine.date, BankLine.line_id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    reviews = _reviews(db, run, [f"line:{r.line_id}" for r in rows])
    later = svc.lines_cleared_in(db, run, [r.line_id for r in rows if r.match_no is None])
    items = [_line_view(r, reviews.get(f"line:{r.line_id}")) | {"cleared_in": later.get(r.line_id)} for r in rows]
    # Earlier weeks' open items show as lines of a weekly run (on the first page) until they clear
    if run.period_start and state in ("open", "all") and not category:
        carried = [l for l in svc.carried_lines(db, run) if (not side or l["side"] == side) and _hit(l, q)]
        if page == 1:
            item_reviews = _reviews(db, run, [f"item:{l['register_id']}" for l in carried])
            items += [l | {"match_id": None, "level": None, "review": item_reviews.get(f"item:{l['register_id']}")}
                      for l in carried]
        total += len(carried)
    return {"total": total, "page": page, "page_size": page_size, "items": items}


def _amount_paise(q: str) -> int | None:
    text = q.strip().replace(",", "").replace("₹", "").replace("Rs", "").strip()
    try:
        return round(abs(float(text)) * 100)
    except ValueError:
        return None


def _search_filter(q: str):
    """Cheque / document number, reference, narration, party, bank name ... or an amount (sign ignored)."""
    needle = BankLine.search.ilike(f"%{q.strip().upper()}%")
    paise = _amount_paise(q)
    return needle | func.abs(BankLine.amount).__eq__(paise) if paise else needle


def _hit(line: dict, q: str) -> bool:
    if not q.strip():
        return True
    if (paise := _amount_paise(q)) and abs(line["amount"]) == paise:
        return True
    return q.strip().upper() in " ".join(str(v) for v in line.values() if isinstance(v, str | int)).upper()


@router.post("/runs/{run_id}/files")
def replace_file(run_id: int, body: ReplaceFile, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    """Replace or delete the SAP or bank file of the latest draft week (the week gets a new run id)."""
    new = svc.replace_file(db, user, _run(db, run_id), body.side, body.upload_id, body.reset_from)
    return _run_view(db, new, full=True)


@router.post("/runs/{run_id}/carry-forward")
def carry_forward(run_id: int, body: CarryForward, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    return {"carried": svc.carry_forward(db, run, user, body.lines, body.comment), "run": _run_view(db, run)}


@router.post("/runs/{run_id}/carry-forward/undo")
def carry_forward_undo(run_id: int, body: CarryForward, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    return {"undone": svc.carry_forward(db, run, user, body.lines, back=True), "run": _run_view(db, run)}


@router.get("/runs/{run_id}/matches")
def list_matches(
    run_id: int,
    level: str | None = None,
    flagged: bool = False,
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    run = _run(db, run_id)
    if level and level not in LEVELS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown level {level!r}")
    query = select(BankMatch).where(BankMatch.run_id == run_id)
    if level:
        query = query.where(BankMatch.level == level)
    if flagged:
        query = query.where(func.jsonb_array_length(BankMatch.flags) > 0)
    if q.strip():
        hits = select(BankLine.match_no).where(BankLine.run_id == run_id, BankLine.search.ilike(f"%{q.strip().upper()}%"))
        query = query.where(BankMatch.match_no.in_(hits))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    matches = db.scalars(query.order_by(BankMatch.match_no).offset((page - 1) * page_size).limit(page_size)).all()
    ids = [i for m in matches for i in m.gl_ids + m.bank_ids]
    lines = {r.line_id: r for r in db.scalars(select(BankLine).where(BankLine.run_id == run_id, BankLine.line_id.in_(ids)))}
    reviews = _reviews(db, run, [f"match:{m.match_no}" for m in matches])
    names = _names(db, *(m.created_by for m in matches))
    return {"total": total, "page": page, "page_size": page_size, "items": [
        {"match_no": m.match_no, "level": m.level, "reason": m.reason, "flags": m.flags, "gl_amount": m.gl_amount,
         "bank_amount": m.bank_amount, "diff": m.diff, "manual_by": names.get(m.created_by),
         "lines": [_line_view(lines[i]) for i in m.gl_ids + m.bank_ids if i in lines],
         "review": reviews.get(f"match:{m.match_no}")} for m in matches]}


@router.post("/runs/{run_id}/matches")
def create_match(run_id: int, body: ManualMatch, db: Session = Depends(get_db),
                 user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    match = svc.manual_match(db, run, user, body.gl, body.bank, body.reason)
    return {"match": match, "run": _run_view(db, run, full=True)}


@router.post("/runs/{run_id}/matches/{match_no}/unmatch")
def remove_match(run_id: int, match_no: int, body: Reason, db: Session = Depends(get_db),
                 user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    svc.unmatch(db, run, user, match_no, body.reason)
    return _run_view(db, run, full=True)


@router.put("/runs/{run_id}/opening")
def set_opening(run_id: int, body: Opening, db: Session = Depends(get_db),
                user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    svc.set_opening(db, run, user, _paise(body.sap_opening_rupees))
    return _run_view(db, run, full=True)


@router.put("/runs/{run_id}/reviews/{target}")
def review(run_id: int, target: str, body: Review, db: Session = Depends(get_db),
           user: User = Depends(require_roles("maker", "checker"))):
    return svc.record_decision(db, _run(db, run_id), user, target, body.decision, body.comment)


@router.put("/runs/{run_id}/reviews")
def review_many(run_id: int, body: Reviews, db: Session = Depends(get_db),
                user: User = Depends(require_roles("maker", "checker"))):
    """One decision for many items at once, e.g. every salary line paid in the next month."""
    return svc.record_decisions(db, _run(db, run_id), user, body.targets, body.decision, body.comment)


@router.post("/runs/{run_id}/set-aside")
def set_aside(run_id: int, body: SetAside, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    """Take this month's open lines out of the reconciliation and its BRS (by hand, with a reason)."""
    run = _run(db, run_id)
    return {"set_aside": svc.set_aside(db, run, user, body.lines, body.reason), "run": _run_view(db, run)}


@router.post("/runs/{run_id}/bring-back")
def bring_back(run_id: int, body: SetAside, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    return {"brought_back": svc.set_aside(db, run, user, body.lines, body.reason, back=True), "run": _run_view(db, run)}


@router.post("/runs/{run_id}/delete")
def delete_run(run_id: int, body: Reason, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    svc.delete_run(db, _run(db, run_id), user, body.reason)
    return {"deleted": run_id}


@router.post("/runs/{run_id}/rebuild")
def rebuild(run_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    runs = svc.rebuild_from(db, _run(db, run_id), user)
    return {"runs": [_run_view(db, r) for r in runs]}


@router.post("/runs/{run_id}/submit")
def submit(run_id: int, body: StateChange, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a draft can be submitted")
    if not run.controls_ok:
        raise HTTPException(status.HTTP_409_CONFLICT, "Control checks do not tie; this run cannot be submitted")
    if run.sap_opening_paise is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Enter the SAP opening balance so the BRS can be proved")
    progress = svc.review_progress(db, run)
    if progress["missing"]:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{len(progress['missing'])} open items or flagged matches still need a review decision")
    run.state, run.submitted_by, run.submitted_at = "submitted", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "bank_run_submitted", "bank_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/approve")
def approve(run_id: int, body: StateChange, db: Session = Depends(get_db),
            user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a submitted run can be approved")
    if user.id in (run.submitted_by, run.created_by):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The checker must be a different person from the maker")
    run.state, run.approved_by, run.approved_at = "approved", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "bank_run_approved", "bank_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/send-back")
def send_back(run_id: int, body: StateChange, db: Session = Depends(get_db),
              user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted run can be sent back")
    if not body.comment.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say why the run is sent back")
    run.state, run.submitted_by, run.submitted_at = "draft", None, None
    audit.record(db, user, "bank_run_sent_back", "bank_run", run_id, comment=body.comment.strip())
    db.commit()
    return _run_view(db, run, full=True)


@router.get("/runs/{run_id}/excel")
def excel(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = _run(db, run_id)
    lines, matches = svc.load_run_state(db, run)
    reviews = _reviews(db, run, svc.review_targets(db, run))
    files = svc.latest_files(run)
    sap = db.get(Upload, files["sap"]) if files["sap"] else None
    bank = db.get(Upload, files["bank"]) if files["bank"] else None
    buffer = io.BytesIO()
    write_bank_excel(buffer, account=run.account, month=svc.period_label(run), lines=lines, matches=matches, summary=run.summary,
                     reviews=reviews, brought_forward=svc.brought_forward_view(db, run), run_info={
                         "run_id": run.id, "run_by": _names(db, run.created_by).get(run.created_by, ""),
                         "sap_file": sap.file_name if sap else "(deleted)", "bank_file": bank.file_name if bank else "(deleted)",
                         "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M")})
    audit.record(db, user, "bank_excel_downloaded", "bank_run", run_id)
    db.commit()
    buffer.seek(0)
    name = f"BRS_{run.account.replace(' ', '_')}_{run.month}_run{run.id}.xlsx"
    return StreamingResponse(buffer, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------- open items register ----------

def _item_view(item: BankOpenItem, settings: BankSettings, as_of: str, names: dict[int, str]) -> dict:
    return {"id": item.id, "side": item.side, "origin_month": item.origin_month, "origin_run_id": item.origin_run_id,
            "line_id": item.line_id, "date": item.date, "amount": item.amount,
            "category": item.category if item.cleared_month else svc.item_category(item, settings, as_of),
            "age": age_bucket(item.date, as_of), "data": item.data,
            "cleared_month": item.cleared_month, "cleared_run_id": item.cleared_run_id, "cleared_how": item.cleared_how,
            "decision": item.decision, "comment": item.comment, "decided_by": names.get(item.decided_by),
            "decided_at": item.decided_at.isoformat() if item.decided_at else None}


def _register_query(db: Session, account: str, before: str | None, status_: str):
    query = select(BankOpenItem).where(BankOpenItem.account == account)
    if before:  # what was brought forward into that month
        query = query.where(BankOpenItem.origin_month < before)
        if status_ == "open":
            query = query.where((BankOpenItem.cleared_month.is_(None)) | (BankOpenItem.cleared_month > before))
    elif status_ == "open":
        query = query.where(BankOpenItem.cleared_month.is_(None))
    if status_ == "cleared":
        query = query.where(BankOpenItem.cleared_month.is_not(None))
    return query


@router.get("/register")
def register(
    account: str,
    before: str | None = Query(None, pattern=r"^\d{4}-\d{2}(-\d{2})?$"),
    status_: str = Query("open", alias="status", pattern="^(open|cleared|all)$"),
    side: str | None = Query(None, pattern="^(sap|bank)$"),
    q: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """The account's open items register: every line still open at the end of the month it came from."""
    runs = svc.account_runs(db, account)
    latest = runs[-1] if runs else None
    month = before or (latest.month if latest else None)
    as_of = svc.period_end(month) if month else ""
    settings = BankSettings.from_json(latest.settings) if latest else BankSettings()
    items = db.scalars(_register_query(db, account, before, status_).order_by(BankOpenItem.side, BankOpenItem.date,
                                                                               BankOpenItem.id)).all()
    if side:
        items = [i for i in items if i.side == side]
    if q.strip():
        needle = q.strip().upper()
        items = [i for i in items if needle in " ".join(str(v) for v in i.data.values() if v).upper()]
    names = _names(db, *(i.decided_by for i in items))
    views = [_item_view(i, settings, as_of, names) for i in items]

    def totals(group):
        return {"lines": len(group), "amount": sum(v["amount"] for v in group),
                "undecided": sum(1 for v in group if not v["decision"] and not v["cleared_month"])}
    return {
        "account": account, "as_of": as_of, "before": before, "status": status_,
        "latest_run": {"id": latest.id, "month": latest.month, "state": latest.state} if latest else None,
        "accounts": sorted({a for (a,) in db.execute(select(BankRun.account).distinct())}),
        "totals": {s_: totals([v for v in views if v["side"] == s_]) for s_ in ("sap", "bank")},
        "by_age": [{"age": a, **totals([v for v in views if v["age"] == a])}
                   for a in dict.fromkeys(v["age"] for v in sorted(views, key=lambda v: v["date"], reverse=True))],
        "by_month": [{"month": m, **totals([v for v in views if v["origin_month"] == m])}
                     for m in sorted({v["origin_month"] for v in views})],
        "items": views,
    }


@router.put("/register/items/{item_id}/decision")
def decide(item_id: int, body: Review, db: Session = Depends(get_db),
           user: User = Depends(require_roles("maker", "checker"))):
    item = db.get(BankOpenItem, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Register item not found")
    if item.cleared_month:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This item was cleared in {item.cleared_month}")
    svc.decide_item(db, user, item, body.decision, body.comment)
    db.commit()
    return {"id": item.id, "decision": item.decision, "comment": item.comment, "by": user.display_name,
            "at": item.decided_at.isoformat()}


@router.put("/register/decisions")
def decide_many(body: RegisterDecisions, db: Session = Depends(get_db),
                user: User = Depends(require_roles("maker", "checker"))):
    return {"decided": svc.decide_items(db, user, body.account.strip(), body.items, body.decision, body.comment)}


@router.post("/register/set-aside")
def register_set_aside(body: RegisterSetAside, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run, n = svc.register_set_aside(db, user, body.account.strip(), body.items, body.reason)
    return {"set_aside": n, "run": _run_view(db, run)}


@router.post("/register/bring-back")
def register_bring_back(body: RegisterSetAside, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run, n = svc.register_set_aside(db, user, body.account.strip(), body.items, body.reason, back=True)
    return {"brought_back": n, "run": _run_view(db, run)}


@router.post("/register/match")
def register_match(body: RegisterMatch, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run, match = svc.register_match(db, user, body.account.strip(), body.items, body.reason)
    return {"run": _run_view(db, run), "match": match}


@router.get("/register/excel")
def register_excel(account: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    runs = svc.account_runs(db, account)
    if not runs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No bank runs for {account}")
    latest = runs[-1]
    as_of = svc.period_end(latest.month)
    settings = BankSettings.from_json(latest.settings)
    items = db.scalars(_register_query(db, account, None, "open").order_by(BankOpenItem.side, BankOpenItem.date)).all()
    names = _names(db, *(i.decided_by for i in items))
    buffer = io.BytesIO()
    write_register_excel(buffer, account=account, as_of=as_of,
                         items=[_item_view(i, settings, as_of, names) for i in items])
    audit.record(db, user, "bank_register_downloaded", "bank_register", account, items=len(items))
    db.commit()
    buffer.seek(0)
    name = f"Open_items_{account.replace(' ', '_')}_{latest.month}.xlsx"
    return StreamingResponse(buffer, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db), user: User = Depends(current_user)):
    current = svc.active_settings(db)
    history = db.scalars(select(RuleSet).where(RuleSet.module == svc.MODULE).order_by(RuleSet.version.desc()).limit(20))
    return {"active": {"version": current.version, "settings": current.rules[0], "note": current.note},
            "history": [{"version": h.version, "note": h.note,
                         "created_at": h.created_at.isoformat() if h.created_at else None} for h in history]}


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    try:
        saved = svc.save_settings(db, user, body.settings, body.note.strip())
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid settings: {exc}") from exc
    return {"version": saved.version, "settings": saved.rules[0]}


# ---------- bank statement layouts ----------

def _statement_upload(db: Session, upload_id: int) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != "bank_statement":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No bank statement upload with that id")
    return upload


def _layout_view(db: Session, row: StatementLayout) -> dict:
    uses = db.scalar(select(func.count()).select_from(BankRun).where(
        BankRun.layout_id.in_(select(StatementLayout.id).where(StatementLayout.code == row.code))))
    return {"id": row.id, "code": row.code, "version": row.version, "name": row.name, "bank": row.bank,
            "active": row.active, "note": row.note, "layout": row.layout, "runs": uses,
            "created_by": _names(db, row.created_by).get(row.created_by) if row.created_by else "Built in",
            "created_at": row.created_at.isoformat() if row.created_at else None}


@router.get("/layouts")
def list_layouts(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = layouts.current_layouts(db)
    db.commit()  # keeps the built-in layouts created on first use
    return {"roles": ROLES, "amount_styles": list(AMOUNT_STYLES), "items": [_layout_view(db, r) for r in rows]}


@router.get("/layouts/detect/{upload_id}")
def detect_layout(upload_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    """The Hub's guess for a statement in a layout it has not seen: header row, sample rows, suggested fields."""
    upload = _statement_upload(db, upload_id)
    found = layouts.detection(checked_path(upload))
    return {**found.to_json(), "roles": ROLES, "file_name": upload.file_name}


@router.post("/layouts/preview")
def preview_layout(body: LayoutDraft, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    """Try a column choice on the uploaded file: parsed lines, totals and the balance check. Saves nothing."""
    upload = _statement_upload(db, body.upload_id)
    layout, statement = layouts.build(checked_path(upload), body.columns, body.name, body.bank, body.invert_sign)
    return layouts.preview_view(layout, statement)


@router.post("/layouts")
def save_layout(body: LayoutDraft, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    upload = _statement_upload(db, body.upload_id)
    row = layouts.save(db, user, upload, checked_path(upload), body.columns, body.name, body.bank, body.invert_sign)
    db.refresh(upload)
    return {"layout": _layout_view(db, row), "upload": upload_view(upload)}


@router.put("/layouts/{code}")
def change_layout(code: str, body: LayoutChange, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("admin"))):
    row = layouts.update(db, user, code, body.name, body.bank, body.active, body.note.strip())
    return _layout_view(db, row)
