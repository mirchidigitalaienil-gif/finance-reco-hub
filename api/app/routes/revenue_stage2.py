"""Revenue reco stage 2: Final EMSIS vs SAP revenue dump on Frequency, Vertical, Parent IO and the document check."""

import io
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import DECISIONS, RuleSet, Run, Stage2Item, Stage2Line, Stage2Review, Stage2Run, Upload, User
from app.security import current_user, require_roles
from app.services import revenue_close as close_svc
from app.services import revenue_stage2 as svc
from app.services.uploads import checked_path, upload_view
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE
from recon_core.revenue.stage2 import STATUSES, sap_file_summary
from recon_core.revenue.stage2_excel import write_rev_dump_final, write_stage2_excel
from recon_core.sources.base import load_source
from recon_core.sources.revenue import SAP_REV

router = APIRouter(prefix="/api/revenue/stage2", tags=["revenue stage 2"])

MAX_PAGE = 500
MAX_LINES = 500  # per side in an item's drill-down
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class NewRun(BaseModel):
    stage1_run_id: int
    sap_upload_id: int
    ptoc_upload_id: int | None = None  # required: the month's PTOC report
    tolerance_rupees: float = Field(DEFAULT_TOLERANCE_PAISE / 100, ge=0, le=100_000)


class Review(BaseModel):
    param: str
    code: str = Field("", max_length=64)
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class StateChange(BaseModel):
    comment: str = Field("", max_length=2000)


class MastersBody(BaseModel):
    masters: dict
    note: str = Field("", max_length=500)


class ImportBody(BaseModel):
    upload_id: int
    note: str = Field("", max_length=500)


def _names(db: Session, *ids) -> dict[int, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(wanted)))}


def _run(db: Session, run_id: int) -> Stage2Run:
    run = db.get(Stage2Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stage 2 run not found")
    return run


def _params(run: Stage2Run) -> tuple[str, ...]:
    """The parameters this run compares (runs made before PTOC also had Location)."""
    return svc.run_logic(run).params


def _pending_by_param(db: Session, run: Stage2Run) -> dict[str, int]:
    """Items that need a decision and have none yet, per parameter."""
    run_id, params = run.id, _params(run)
    rows = db.execute(
        select(Stage2Item.param, func.count()).select_from(Stage2Item)
        .outerjoin(Stage2Review, (Stage2Review.run_id == Stage2Item.run_id)
                   & (Stage2Review.target == func.concat(Stage2Item.param, ":", Stage2Item.code)))
        .where(Stage2Item.run_id == run_id, Stage2Item.param.in_(params), Stage2Item.needs_decision.is_(True),
               or_(Stage2Review.target.is_(None), Stage2Review.decision.is_(None)))
        .group_by(Stage2Item.param)
    ).all()
    found = dict(rows)
    return {p: int(found.get(p, 0)) for p in params}


def _decisions(db: Session, run: Stage2Run) -> tuple[int, int]:
    """(items that need a decision, of which still without one) over the run's parameters."""
    needed = select(Stage2Item).where(Stage2Item.run_id == run.id, Stage2Item.param.in_(_params(run)),
                                      Stage2Item.needs_decision.is_(True))
    total = db.scalar(select(func.count()).select_from(needed.subquery()))
    return total, sum(_pending_by_param(db, run).values())


def _run_view(db: Session, run: Stage2Run, full: bool = False) -> dict:
    names = _names(db, run.created_by, run.submitted_by, run.approved_by)
    needed, pending = _decisions(db, run)
    stage1 = db.get(Run, run.stage1_run_id)
    view = {
        "id": run.id, "month": run.month, "period": run.period, "state": run.state, "controls_ok": run.controls_ok,
        "tolerance_paise": run.tolerance_paise, "stage1_run_id": run.stage1_run_id,
        "stage1_state": stage1.state if stage1 else None,
        "created_by": names.get(run.created_by), "created_at": run.created_at.isoformat(),
        "submitted_by": names.get(run.submitted_by),
        "submitted_at": run.submitted_at.isoformat() if run.submitted_at else None,
        "approved_by": names.get(run.approved_by),
        "approved_at": run.approved_at.isoformat() if run.approved_at else None,
        "totals": run.summary["totals"], "statuses": run.summary["statuses"],
        "decisions_needed": needed, "pending_decisions": pending,
        "masters_version": run.summary["masters"]["version"],
        "params": list(_params(run)),
    }
    if full:
        view["summary"] = run.summary
        view["close"] = close_svc.run_close_view(db, 2, run)
        view["uploads"] = {"sap": upload_view(db.get(Upload, run.sap_upload_id)),
                           "ptoc": upload_view(db.get(Upload, run.ptoc_upload_id)) if run.ptoc_upload_id else None}
        view["pending_by_param"] = _pending_by_param(db, run)
    return view


def _review_view(review: Stage2Review | None, names: dict[int, str]) -> dict | None:
    if review is None:
        return None
    return {"decision": review.decision, "comment": review.comment, "by": names.get(review.reviewed_by),
            "at": review.reviewed_at.isoformat()}


def _item_view(item: Stage2Item, review: Stage2Review | None, names: dict[int, str]) -> dict:
    return {**{c: getattr(item, c) for c in svc.ITEM_FIELDS}, "review": _review_view(review, names)}


# ---------- runs ----------

@router.post("/runs")
def new_run(body: NewRun, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = svc.create_run(db, user, body.stage1_run_id, body.sap_upload_id, body.ptoc_upload_id,
                         round(body.tolerance_rupees * 100))
    return _run_view(db, run, full=True)


@router.get("/runs")
def list_runs(month: str | None = None, stage1_run_id: int | None = None, db: Session = Depends(get_db),
              user: User = Depends(current_user)):
    query = select(Stage2Run).order_by(Stage2Run.id.desc()).limit(100)
    if month:
        query = query.where(Stage2Run.month == month)
    if stage1_run_id:
        query = query.where(Stage2Run.stage1_run_id == stage1_run_id)
    return [_run_view(db, r) for r in db.scalars(query)]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _run_view(db, _run(db, run_id), full=True)


@router.get("/runs/{run_id}/items")
def list_items(
    run_id: int,
    param: str = Query(..., pattern="^(location|frequency|vertical|io|order)$"),
    status_in: list[str] = Query(default=[], alias="status"),
    direction: str | None = Query(None, pattern="^(emsis|sap)$"),
    q: str = "",
    needs_decision: bool = False,
    unreviewed: bool = False,
    unmapped: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """One parameter's items. direction=emsis: codes in EMSIS (looked up in SAP); sap: codes in SAP."""
    _run(db, run_id)
    unknown = [s for s in status_in if s not in STATUSES]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown status: {', '.join(unknown)}")
    query = (
        select(Stage2Item, Stage2Review)
        .outerjoin(Stage2Review, (Stage2Review.run_id == Stage2Item.run_id)
                   & (Stage2Review.target == func.concat(Stage2Item.param, ":", Stage2Item.code)))
        .where(Stage2Item.run_id == run_id, Stage2Item.param == param)
    )
    if status_in:
        query = query.where(Stage2Item.status.in_(status_in))
    if direction == "emsis":
        query = query.where(Stage2Item.emsis_rows.is_not(None))
    elif direction == "sap":
        query = query.where(Stage2Item.sap_rows.is_not(None))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Stage2Item.code.ilike(like), Stage2Item.name.ilike(like)))
    if needs_decision:
        query = query.where(Stage2Item.needs_decision.is_(True))
    if unreviewed:
        query = query.where(or_(Stage2Review.target.is_(None), Stage2Review.decision.is_(None)))
    if unmapped:
        query = query.where(Stage2Item.unmapped.is_(True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(func.abs(Stage2Item.gap_paise).desc(), Stage2Item.code)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    names = _names(db, *(r.reviewed_by for _, r in rows if r))
    return {"total": total, "page": page, "page_size": page_size, "items": [_item_view(i, r, names) for i, r in rows]}


def _line_filter(param: str, code: str):
    column = {"location": Stage2Line.location, "frequency": Stage2Line.frequency, "vertical": Stage2Line.vertical,
              "io": Stage2Line.io, "order": Stage2Line.order_key}[param]
    return column == code


def _line_view(line: Stage2Line) -> dict:
    """amount_paise is the compared figure (EMSIS Net Amount, or SAP revenue turned positive); a SAP line's
    amount exactly as in the dump (credit negative) is sap_amount_paise."""
    data = {k: v for k, v in line.data.items() if k not in ("amount_paise", "sap_paise")}
    view = {**data, "line_id": line.line_id, "side": line.side, "manual": line.manual, "location": line.location,
            "frequency": line.frequency, "vertical": line.vertical, "io": line.io, "order_key": line.order_key,
            "amount_paise": line.amount_paise}
    if line.side == "sap":
        view["sap_amount_paise"] = line.data.get("amount_paise")
    return view


@router.get("/runs/{run_id}/item")
def item_detail(run_id: int, param: str = Query(..., pattern="^(location|frequency|vertical|io|order)$"),
                code: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)):
    """One item with the EMSIS rows and SAP lines behind it, split by order, and the manual entries on it."""
    _run(db, run_id)
    item = db.get(Stage2Item, (run_id, param, code))
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found in this run")
    review = db.get(Stage2Review, (run_id, f"{param}:{code}"))
    lines = db.scalars(select(Stage2Line).where(Stage2Line.run_id == run_id, _line_filter(param, code))
                       .order_by(Stage2Line.side, func.abs(Stage2Line.amount_paise).desc())).all()
    counted = [l for l in lines if not l.manual]
    manual = [l for l in lines if l.manual]
    orders: dict[str, dict] = defaultdict(lambda: {"emsis_rows": 0, "emsis_paise": 0, "sap_rows": 0, "sap_paise": 0})
    for line in counted:
        o = orders[line.order_key]
        o[f"{line.side}_rows"] += 1
        o[f"{line.side}_paise"] += line.amount_paise
    order_list = sorted(
        ({"order_key": k, **v, "gap_paise": v["emsis_paise"] - v["sap_paise"]} for k, v in orders.items()),
        key=lambda o: (-abs(o["gap_paise"]), o["order_key"]))
    names = _names(db, review.reviewed_by if review else None)
    emsis = [l for l in counted if l.side == "emsis"]
    sap = [l for l in counted if l.side == "sap"]
    return {
        **_item_view(item, review, names),
        "orders": order_list,
        "emsis": {"total": len(emsis), "items": [_line_view(l) for l in emsis[:MAX_LINES]]},
        "sap": {"total": len(sap), "items": [_line_view(l) for l in sap[:MAX_LINES]]},
        "manual": {"total": len(manual), "amount_paise": sum(l.amount_paise for l in manual),
                   "items": [_line_view(l) for l in manual[:MAX_LINES]]},
    }


@router.put("/runs/{run_id}/reviews")
def review_item(run_id: int, body: Review, db: Session = Depends(get_db),
                user: User = Depends(require_roles("maker", "checker"))):
    run = _run(db, run_id)
    if run.state == "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is approved and locked")
    item = db.get(Stage2Item, (run_id, body.param, body.code))
    if item is None or body.param not in _params(run):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found among the parameters of this run")
    if body.decision is not None and body.decision not in DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(DECISIONS)}")
    target = f"{body.param}:{body.code}"
    review = db.get(Stage2Review, (run_id, target))
    before = None if review is None else {"decision": review.decision, "comment": review.comment}
    if review is None:
        review = Stage2Review(run_id=run_id, target=target, reviewed_by=user.id)
        db.add(review)
    review.decision, review.comment = body.decision, body.comment.strip()
    review.reviewed_by, review.reviewed_at = user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage2_item_reviewed", "stage2_run", run_id, target=target, before=before,
                 after={"decision": review.decision, "comment": review.comment})
    db.commit()
    return _item_view(item, review, {user.id: user.display_name})


@router.get("/runs/{run_id}/manual")
def manual_entries(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Manual SAP entries (Type SS) of the period, by document and profit centre, with their lines."""
    run = _run(db, run_id)
    lines = db.scalars(select(Stage2Line).where(Stage2Line.run_id == run_id, Stage2Line.manual.is_(True))
                       .order_by(Stage2Line.line_id)).all()
    by_entry: dict[tuple, list] = defaultdict(list)
    for line in lines:
        by_entry[(line.data.get("document_no"), line.data.get("profit_center"))].append(_line_view(line))
    entries = [{**e, "lines_detail": by_entry.get((e["document_no"], e["profit_center"]), [])}
               for e in run.summary.get("manual_entries", [])]
    return {"total": len(entries), "items": entries}


@router.post("/runs/{run_id}/submit")
def submit(run_id: int, body: StateChange, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 2, run)
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a draft can be submitted")
    if not run.controls_ok:
        raise HTTPException(status.HTTP_409_CONFLICT, "Control totals do not tie; this run cannot be submitted")
    _, pending = _decisions(db, run)
    if pending:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{pending} differences still need a review decision")
    run.state, run.submitted_by, run.submitted_at = "submitted", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage2_run_submitted", "stage2_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/approve")
def approve(run_id: int, body: StateChange, db: Session = Depends(get_db),
            user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 2, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a submitted run can be approved")
    if user.id in (run.submitted_by, run.created_by):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The checker must be a different person from the maker")
    run.state, run.approved_by, run.approved_at = "approved", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage2_run_approved", "stage2_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/send-back")
def send_back(run_id: int, body: StateChange, db: Session = Depends(get_db),
              user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 2, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted run can be sent back")
    if not body.comment.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say why the run is sent back")
    run.state, run.submitted_by, run.submitted_at = "draft", None, None
    audit.record(db, user, "stage2_run_sent_back", "stage2_run", run_id, comment=body.comment.strip())
    db.commit()
    return _run_view(db, run, full=True)


def excel_file(db: Session, run: Stage2Run, user: User) -> tuple[str, io.BytesIO]:
    """The stage 2 workbook (file name, contents); audited, the caller commits."""
    result = svc.recompute(db, run)
    reviews = {r.target: {"decision": r.decision, "comment": r.comment}
               for r in db.scalars(select(Stage2Review).where(Stage2Review.run_id == run.id))}
    names = _names(db, run.created_by)
    buffer = io.BytesIO()
    write_stage2_excel(result, buffer, reviews=reviews, run_info={
        "run_id": run.id, "run_by": names.get(run.created_by, ""), "stage1_run": f"#{run.stage1_run_id}",
        "masters": f"version {run.summary['masters']['version']}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "emsis_file": run.summary["files"]["emsis"]["file_name"], "sap_file": run.summary["files"]["sap"]["file_name"],
        "ptoc_file": run.summary["files"].get("ptoc", {}).get("file_name", ""),
    })
    audit.record(db, user, "stage2_excel_downloaded", "stage2_run", run.id)
    buffer.seek(0)
    return f"revenue_reco_stage2_{run.month}_run{run.id}.xlsx", buffer


def rev_dump_final_file(db: Session, run: Stage2Run, user: User) -> tuple[str, io.BytesIO]:
    """The SAP dump with Finance's yellow columns (file name, contents); audited, the caller commits."""
    masters = svc.masters_of(db.get(RuleSet, run.masters_id))
    buffer = io.BytesIO()
    stats = write_rev_dump_final(checked_path(db.get(Upload, run.sap_upload_id)), masters, buffer,
                                 io_map=svc.run_io_map(db, run))
    audit.record(db, user, "rev_dump_final_downloaded", "stage2_run", run.id, **stats)
    buffer.seek(0)
    month = datetime.strptime(run.month, "%Y%m").strftime("%b%y")
    return f"Rev Dump_Final {month} run{run.id}.xlsx", buffer


@router.get("/runs/{run_id}/excel")
def download_excel(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    name, buffer = excel_file(db, _run(db, run_id), user)
    db.commit()
    return StreamingResponse(buffer, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/runs/{run_id}/rev-dump-final")
def download_rev_dump_final(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The SAP dump as exported with Finance's yellow columns (Frequency, Freq Name, Vertical, Category, Parent IO,
    AA), using the masters version and the PTOC of this run."""
    name, buffer = rev_dump_final_file(db, _run(db, run_id), user)
    db.commit()
    return StreamingResponse(buffer, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------- SAP dump and masters ----------

@router.get("/sap-uploads/{upload_id}/periods")
def sap_periods(upload_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The fiscal periods inside an uploaded SAP dump, to check the month is there before running."""
    upload = svc.get_sap_upload(db, upload_id)
    return sap_file_summary(load_source(checked_path(upload), SAP_REV))["periods"]


def _masters_view(db: Session, rule_set: RuleSet) -> dict:
    names = _names(db, rule_set.created_by)
    # Through Masters, so versions saved before a field existed show its default (e.g. the child IO types).
    return {"id": rule_set.id, "version": rule_set.version, "note": rule_set.note,
            "masters": svc.masters_of(rule_set).to_json(),
            "counts": svc.counts(rule_set.rules[0]), "created_by": names.get(rule_set.created_by),
            "created_at": rule_set.created_at.isoformat() if rule_set.created_at else None}


@router.get("/masters")
def get_masters(db: Session = Depends(get_db), user: User = Depends(current_user)):
    active = svc.active_masters(db)
    history = db.scalars(select(RuleSet).where(RuleSet.module == svc.MASTERS_MODULE)
                         .order_by(RuleSet.version.desc()).limit(50)).all()
    return {"active": _masters_view(db, active),
            "history": [{k: v for k, v in _masters_view(db, h).items() if k != "masters"} for h in history]}


@router.put("/masters")
def put_masters(body: MastersBody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    return _masters_view(db, svc.save_masters(db, user, body.masters, body.note.strip()))


@router.post("/masters/import")
def import_masters(body: ImportBody, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    rule_set, report = svc.import_masters(db, user, body.upload_id, body.note.strip())
    return {**_masters_view(db, rule_set), "report": report}


@router.post("/masters/import-final")
def import_final_file(body: ImportBody, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    """Seed the final file's MIS lookups from a previous final revenue file (Finance's Book7)."""
    rule_set, report = svc.import_final_file(db, user, body.upload_id, body.note.strip())
    return {**_masters_view(db, rule_set), "report": report}
