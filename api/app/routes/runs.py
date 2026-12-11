import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import DECISIONS, KeyReview, Run, RunKey, RunRow, Upload, User
from app.security import current_user, require_roles
from app.services import revenue_close as close_svc
from app.services.revenue import create_run, recompute
from app.services.uploads import checked_path, upload_view
from recon_core.revenue.excel import write_stage1_excel
from recon_core.revenue.final_emsis import write_final_emsis
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE, STATUSES

router = APIRouter(prefix="/api/revenue/runs", tags=["revenue runs"])

MAX_PAGE = 500


class NewRun(BaseModel):
    obr_upload_id: int
    emsis_upload_id: int
    tolerance_rupees: float = Field(DEFAULT_TOLERANCE_PAISE / 100, ge=0, le=100_000)


class Review(BaseModel):
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class StateChange(BaseModel):
    comment: str = Field("", max_length=2000)


def _user_names(db: Session, *ids) -> dict[int, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(wanted)))}


def _run(db: Session, run_id: int) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    return run


def _run_view(db: Session, run: Run, full: bool = False) -> dict:
    names = _user_names(db, run.created_by, run.submitted_by, run.approved_by)
    view = {
        "id": run.id, "month": run.month, "state": run.state, "controls_ok": run.controls_ok,
        "tolerance_paise": run.tolerance_paise,
        "created_by": names.get(run.created_by), "created_at": run.created_at.isoformat(),
        "submitted_by": names.get(run.submitted_by),
        "submitted_at": run.submitted_at.isoformat() if run.submitted_at else None,
        "approved_by": names.get(run.approved_by),
        "approved_at": run.approved_at.isoformat() if run.approved_at else None,
        "statuses": run.summary["statuses"],
        "included": {s: run.summary["sides"][s]["included"] for s in ("obr", "emsis")},
    }
    if full:
        view["summary"] = run.summary
        view["close"] = close_svc.run_close_view(db, 1, run)
        view["uploads"] = {
            "obr": upload_view(db.get(Upload, run.obr_upload_id)),
            "emsis": upload_view(db.get(Upload, run.emsis_upload_id)),
        }
        reviewed = db.scalar(select(func.count()).select_from(KeyReview).where(KeyReview.run_id == run.id))
        view["reviewed_keys"] = reviewed
        view["pending_decisions"] = _pending_decisions(db, run.id)
    return view


def _pending_decisions(db: Session, run_id: int) -> int:
    """Amount/duration differences without a review decision; a run cannot be submitted until this is 0."""
    return db.scalar(
        select(func.count()).select_from(RunKey)
        .outerjoin(KeyReview, (KeyReview.run_id == RunKey.run_id) & (KeyReview.key == RunKey.key))
        .where(RunKey.run_id == run_id, RunKey.status.in_(("Amount difference", "Duration difference")),
               or_(KeyReview.key.is_(None), KeyReview.decision.is_(None)))
    )


def _key_view(k: RunKey, review: KeyReview | None, names: dict[int, str]) -> dict:
    return {
        "key": k.key, "ro": k.ro, "agr": k.agr,
        "obr_rows": k.obr_rows, "obr_paise": k.obr_paise, "obr_duration_x100": k.obr_duration_x100,
        "emsis_rows": k.emsis_rows, "emsis_paise": k.emsis_paise, "emsis_duration_x100": k.emsis_duration_x100,
        "gap_paise": k.gap_paise, "gap_duration_x100": k.gap_duration_x100,
        "status": k.status, "zero_value": k.zero_value,
        "review": None if review is None else {
            "decision": review.decision, "comment": review.comment,
            "by": names.get(review.reviewed_by), "at": review.reviewed_at.isoformat(),
        },
    }


def _row_view(r: RunRow) -> dict:
    return {c: getattr(r, c) for c in (
        "source", "excel_row", "key", "ro", "agr", "net_paise", "duration_x100", "deal_group", "deal_type",
        "gl_account", "gl_desc", "channel_id", "channel_name", "agency", "advertiser", "currency",
        "invoice_type", "excluded_rule", "missing_id", "net_file_paise", "bp_filled", "duration_not_counted")}


@router.post("")
def new_run(body: NewRun, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = create_run(db, user, body.obr_upload_id, body.emsis_upload_id, round(body.tolerance_rupees * 100))
    return _run_view(db, run, full=True)


@router.get("")
def list_runs(month: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = select(Run).order_by(Run.id.desc()).limit(100)
    if month:
        query = query.where(Run.month == month)
    return [_run_view(db, r) for r in db.scalars(query)]


@router.get("/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _run_view(db, _run(db, run_id), full=True)


@router.get("/{run_id}/keys")
def list_keys(
    run_id: int,
    status_in: list[str] = Query(default=[], alias="status"),
    q: str = "",
    min_gap_rupees: float = 0,
    hide_zero: bool = False,
    unreviewed: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    _run(db, run_id)
    unknown = [s for s in status_in if s not in STATUSES]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown status: {', '.join(unknown)}")
    query = (
        select(RunKey, KeyReview)
        .outerjoin(KeyReview, (KeyReview.run_id == RunKey.run_id) & (KeyReview.key == RunKey.key))
        .where(RunKey.run_id == run_id)
    )
    if status_in:
        query = query.where(RunKey.status.in_(status_in))
    if q.strip():
        query = query.where(RunKey.key.ilike(f"%{q.strip()}%"))
    if min_gap_rupees > 0:
        query = query.where(func.abs(RunKey.gap_paise) >= round(min_gap_rupees * 100))
    if hide_zero:
        query = query.where(RunKey.zero_value.is_(False))
    if unreviewed:
        query = query.where(KeyReview.key.is_(None))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(func.abs(RunKey.gap_paise).desc(), RunKey.ro, RunKey.agr)
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    names = _user_names(db, *(r.reviewed_by for _, r in rows if r))
    return {"total": total, "page": page, "page_size": page_size,
            "items": [_key_view(k, r, names) for k, r in rows]}


@router.get("/{run_id}/keys/{key}")
def key_detail(run_id: int, key: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _run(db, run_id)
    k = db.get(RunKey, (run_id, key))
    if k is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Key not found in this run")
    review = db.get(KeyReview, (run_id, key))
    rows = db.scalars(select(RunRow).where(RunRow.run_id == run_id, RunRow.key == key)
                      .order_by(RunRow.source, RunRow.excel_row)).all()
    names = _user_names(db, review.reviewed_by if review else None)
    return {**_key_view(k, review, names),
            "rows": {"obr": [_row_view(r) for r in rows if r.source == "obr"],
                     "emsis": [_row_view(r) for r in rows if r.source == "emsis"]}}


@router.put("/{run_id}/keys/{key}/review")
def review_key(run_id: int, key: str, body: Review, db: Session = Depends(get_db),
               user: User = Depends(require_roles("maker", "checker"))):
    run = _run(db, run_id)
    if run.state == "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is approved and locked")
    if db.get(RunKey, (run_id, key)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Key not found in this run")
    if body.decision is not None and body.decision not in DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(DECISIONS)}")
    review = db.get(KeyReview, (run_id, key))
    before = None if review is None else {"decision": review.decision, "comment": review.comment}
    if review is None:
        review = KeyReview(run_id=run_id, key=key, reviewed_by=user.id)
        db.add(review)
    review.decision, review.comment = body.decision, body.comment.strip()
    review.reviewed_by, review.reviewed_at = user.id, datetime.now(timezone.utc)
    audit.record(db, user, "key_reviewed", "run", run_id, key=key, before=before,
                 after={"decision": review.decision, "comment": review.comment})
    db.commit()
    return _key_view(db.get(RunKey, (run_id, key)), review, {user.id: user.display_name})


@router.get("/{run_id}/rows")
def list_rows(
    run_id: int,
    kind: str = Query("excluded", pattern="^(excluded|missing)$"),
    source: str | None = Query(None, pattern="^(obr|emsis)$"),
    rule: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Row-level lists: rows excluded by a rule, or rows with no RO and no Agreement ID."""
    _run(db, run_id)
    query = select(RunRow).where(RunRow.run_id == run_id)
    if kind == "excluded":
        query = query.where(RunRow.excluded_rule.is_not(None))
        if rule:
            query = query.where(RunRow.excluded_rule == rule)
    else:
        query = query.where(RunRow.excluded_rule.is_(None), RunRow.missing_id.is_(True))
    if source:
        query = query.where(RunRow.source == source)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(RunRow.source, RunRow.excel_row)
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [_row_view(r) for r in items]}


@router.post("/{run_id}/submit")
def submit(run_id: int, body: StateChange, db: Session = Depends(get_db),
           user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 1, run)
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a draft can be submitted")
    if not run.controls_ok:
        raise HTTPException(status.HTTP_409_CONFLICT, "Control totals do not tie; this run cannot be submitted")
    open_issues = _pending_decisions(db, run_id)
    if open_issues:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{open_issues} amount or duration differences still need a review decision")
    run.state, run.submitted_by, run.submitted_at = "submitted", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "run_submitted", "run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/{run_id}/approve")
def approve(run_id: int, body: StateChange, db: Session = Depends(get_db),
            user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 1, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a submitted run can be approved")
    if user.id in (run.submitted_by, run.created_by):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The checker must be a different person from the maker")
    run.state, run.approved_by, run.approved_at = "approved", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "run_approved", "run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/{run_id}/send-back")
def send_back(run_id: int, body: StateChange, db: Session = Depends(get_db),
              user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 1, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted run can be sent back")
    if not body.comment.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say why the run is sent back")
    run.state, run.submitted_by, run.submitted_at = "draft", None, None
    audit.record(db, user, "run_sent_back", "run", run_id, comment=body.comment.strip())
    db.commit()
    return _run_view(db, run, full=True)


def excel_file(db: Session, run: Run, user: User) -> tuple[str, io.BytesIO]:
    """The stage 1 workbook (file name, contents); audited, the caller commits."""
    result = recompute(db, run)
    reviews = {r.key: {"decision": r.decision, "comment": r.comment}
               for r in db.scalars(select(KeyReview).where(KeyReview.run_id == run.id))}
    names = _user_names(db, run.created_by)
    buffer = io.BytesIO()
    write_stage1_excel(result, buffer, reviews=reviews, run_info={
        "run_id": run.id, "run_by": names.get(run.created_by, ""), "rule_set": f"version {run.rule_set_id}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })
    audit.record(db, user, "excel_downloaded", "run", run.id)
    buffer.seek(0)
    return f"revenue_reco_stage1_{run.month}_run{run.id}.xlsx", buffer


def final_emsis_file(db: Session, run: Run, user: User) -> tuple[str, io.BytesIO]:
    """Finance's worked ZEMSIS119 layout (file name, contents); audited, the caller commits."""
    result = recompute(db, run)
    names = _user_names(db, run.created_by)
    buffer = io.BytesIO()
    stats = write_final_emsis(
        result, checked_path(db.get(Upload, run.emsis_upload_id)), buffer,
        run_info={"run": f"#{run.id}", "run by": names.get(run.created_by, ""),
                  "logic": "Brand Placement and duration rules" if run.summary.get("logic") else "earlier logic (run made before the rules)",
                  "downloaded by": user.display_name, "downloaded at": datetime.now().strftime("%Y-%m-%d %H:%M")},
    )
    audit.record(db, user, "final_emsis_downloaded", "run", run.id, tabs=stats["tabs"],
                 brand_placement=stats["brand_placement"])
    buffer.seek(0)
    month = datetime.strptime(run.month, "%Y%m").strftime("%b %Y")
    return f"Final ZEMSIS119 {month} run{run.id}.xlsx", buffer


def _xlsx(name: str, buffer: io.BytesIO) -> StreamingResponse:
    return StreamingResponse(
        buffer, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/{run_id}/excel")
def download_excel(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    name, buffer = excel_file(db, _run(db, run_id), user)
    db.commit()
    return _xlsx(name, buffer)


@router.get("/{run_id}/final-emsis")
def download_final_emsis(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Finance's worked ZEMSIS119 layout (columns A to BP) with Finance's tabs, from this run."""
    name, buffer = final_emsis_file(db, _run(db, run_id), user)
    db.commit()
    return _xlsx(name, buffer)
