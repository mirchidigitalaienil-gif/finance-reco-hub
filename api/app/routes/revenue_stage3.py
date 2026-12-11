"""Revenue reco stage 3: Finance's manual entry trackers vs SAP's manual entries, and the final revenue file."""

import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import DECISIONS, Stage2Run, Stage3Item, Stage3Line, Stage3Proposal, Stage3Review, Stage3Run, Upload, User
from app.security import current_user, require_roles
from app.services import revenue_close as close_svc
from app.services import revenue_stage3 as svc
from app.services.uploads import upload_view
from recon_core.revenue.final_revenue import write_final_revenue, write_manual_entries
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE
from recon_core.revenue.stage3 import STATUSES

router = APIRouter(prefix="/api/revenue/stage3", tags=["revenue stage 3"])

MAX_PAGE = 500
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PROPOSAL_DECISIONS = ("Accepted", "Rejected")


class NewRun(BaseModel):
    stage2_run_id: int
    tracker_upload_ids: list[int] = Field(min_length=1, max_length=50)
    start_serial: int = Field(1, ge=1)
    tolerance_rupees: float = Field(DEFAULT_TOLERANCE_PAISE / 100, ge=0, le=100_000)


class Review(BaseModel):
    document_no: str = Field("", max_length=32)
    profit_center: str = Field("", max_length=16)
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class ProposalDecision(BaseModel):
    decision: str | None = None
    comment: str = Field("", max_length=2000)


class StateChange(BaseModel):
    comment: str = Field("", max_length=2000)


def _names(db: Session, *ids) -> dict[int, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(wanted)))}


def _run(db: Session, run_id: int) -> Stage3Run:
    run = db.get(Stage3Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stage 3 run not found")
    return run


def _review_join():
    return (Stage3Review.run_id == Stage3Item.run_id) & (
        Stage3Review.target == func.concat(Stage3Item.document_no, "|", Stage3Item.profit_center))


def _pending(db: Session, run_id: int) -> dict:
    """What still needs a person: reco items without a decision, proposals without one."""
    items = db.scalar(select(func.count()).select_from(Stage3Item).outerjoin(Stage3Review, _review_join())
                      .where(Stage3Item.run_id == run_id, Stage3Item.needs_decision.is_(True),
                             or_(Stage3Review.target.is_(None), Stage3Review.decision.is_(None))))
    needed = db.scalar(select(func.count()).select_from(Stage3Item)
                       .where(Stage3Item.run_id == run_id, Stage3Item.needs_decision.is_(True)))
    proposals = db.scalar(select(func.count()).select_from(Stage3Proposal)
                          .where(Stage3Proposal.run_id == run_id, Stage3Proposal.decision.is_(None)))
    total_proposals = db.scalar(select(func.count()).select_from(Stage3Proposal).where(Stage3Proposal.run_id == run_id))
    return {"items": int(items), "items_needed": int(needed), "proposals": int(proposals),
            "proposals_total": int(total_proposals)}


def _run_view(db: Session, run: Stage3Run, full: bool = False) -> dict:
    names = _names(db, run.created_by, run.submitted_by, run.approved_by)
    stage2 = db.get(Stage2Run, run.stage2_run_id)
    final = run.summary["final"]
    view = {
        "id": run.id, "month": run.month, "period": run.period, "state": run.state, "controls_ok": run.controls_ok,
        "tolerance_paise": run.tolerance_paise, "stage2_run_id": run.stage2_run_id,
        "stage2_state": stage2.state if stage2 else None, "stage1_run_id": stage2.stage1_run_id if stage2 else None,
        "start_serial": run.start_serial, "end_serial": final["end_serial"],
        "created_by": names.get(run.created_by), "created_at": run.created_at.isoformat(),
        "submitted_by": names.get(run.submitted_by),
        "submitted_at": run.submitted_at.isoformat() if run.submitted_at else None,
        "approved_by": names.get(run.approved_by),
        "approved_at": run.approved_at.isoformat() if run.approved_at else None,
        "totals": run.summary["totals"], "statuses": run.summary["statuses"],
        "final_total_paise": final["total_paise"], "sap_total_paise": run.summary["sap_total_paise"],
        "blocks": final["blocks"], "residuals": final["residuals"], "pending": _pending(db, run.id),
    }
    if full:
        view["summary"] = run.summary
        view["close"] = close_svc.run_close_view(db, 3, run)
        view["uploads"] = [upload_view(db.get(Upload, i)) for i in run.tracker_upload_ids]
    return view


def _review_view(review: Stage3Review | None, names: dict[int, str]) -> dict | None:
    if review is None:
        return None
    return {"decision": review.decision, "comment": review.comment, "by": names.get(review.reviewed_by),
            "at": review.reviewed_at.isoformat()}


def _item_view(item: Stage3Item, review: Stage3Review | None, names: dict[int, str]) -> dict:
    return {"document_no": item.document_no, "profit_center": item.profit_center, "status": item.status,
            "sap_lines": item.sap_lines, "sap_paise": item.sap_paise, "tracker_lines": item.tracker_lines,
            "tracker_paise": item.tracker_paise, "gap_paise": item.gap_paise, "needs_decision": item.needs_decision,
            "duplicate": item.duplicate, **item.data, "review": _review_view(review, names)}


def _proposal_view(p: Stage3Proposal, names: dict[int, str]) -> dict:
    return {"id": p.proposal_id, "kind": p.kind, "station": p.station, "order_key": p.order_key,
            "document_no": p.document_no, "profit_center": p.profit_center, "amount_paise": p.amount_paise,
            "rows": len(p.rows), "reason": p.reason, "decision": p.decision, "comment": p.comment,
            "decided_by": names.get(p.decided_by), "decided_at": p.decided_at.isoformat() if p.decided_at else None}


# ---------- runs ----------

@router.post("/runs")
def new_run(body: NewRun, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = svc.create_run(db, user, body.stage2_run_id, body.tracker_upload_ids, body.start_serial,
                         round(body.tolerance_rupees * 100))
    return _run_view(db, run, full=True)


@router.get("/runs")
def list_runs(month: str | None = None, stage2_run_id: int | None = None, db: Session = Depends(get_db),
              user: User = Depends(current_user)):
    query = select(Stage3Run).order_by(Stage3Run.id.desc()).limit(100)
    if month:
        query = query.where(Stage3Run.month == month)
    if stage2_run_id:
        query = query.where(Stage3Run.stage2_run_id == stage2_run_id)
    return [_run_view(db, r) for r in db.scalars(query)]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _run_view(db, _run(db, run_id), full=True)


@router.get("/next-serial")
def next_serial(month: str = Query(..., pattern=r"^\d{6}$"), db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    """The starting Sl.No. for a month: one after the latest earlier month's final file (None if there is none)."""
    return {"next_serial": svc.next_serial(db, month)}


@router.get("/runs/{run_id}/items")
def list_items(
    run_id: int,
    status_in: list[str] = Query(default=[], alias="status"),
    direction: str | None = Query(None, pattern="^(sap|tracker)$"),
    q: str = "",
    needs_decision: bool = False,
    unreviewed: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Document + profit centre items. direction=sap: entries in SAP (looked up in the trackers); tracker: in the trackers."""
    _run(db, run_id)
    unknown = [s for s in status_in if s not in STATUSES]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown status: {', '.join(unknown)}")
    query = select(Stage3Item, Stage3Review).outerjoin(Stage3Review, _review_join()).where(Stage3Item.run_id == run_id)
    if status_in:
        query = query.where(Stage3Item.status.in_(status_in))
    if direction == "sap":
        query = query.where(Stage3Item.sap_lines.is_not(None))
    elif direction == "tracker":
        query = query.where(Stage3Item.tracker_lines.is_not(None))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Stage3Item.document_no.ilike(like), Stage3Item.profit_center.ilike(like)))
    if needs_decision:
        query = query.where(Stage3Item.needs_decision.is_(True))
    if unreviewed:
        query = query.where(or_(Stage3Review.target.is_(None), Stage3Review.decision.is_(None)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(Stage3Item.needs_decision.desc(), func.abs(Stage3Item.gap_paise).desc(),
                                     Stage3Item.document_no, Stage3Item.profit_center)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    names = _names(db, *(r.reviewed_by for _, r in rows if r))
    return {"total": total, "page": page, "page_size": page_size, "items": [_item_view(i, r, names) for i, r in rows]}


@router.get("/runs/{run_id}/item")
def item_detail(run_id: int, document_no: str = "", profit_center: str = "", db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    """One item with its SAP lines and tracker lines, each with what it was paired with."""
    _run(db, run_id)
    item = db.get(Stage3Item, (run_id, document_no, profit_center))
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found in this run")
    review = db.get(Stage3Review, (run_id, svc.target(document_no, profit_center)))
    lines = db.scalars(select(Stage3Line).where(Stage3Line.run_id == run_id, Stage3Line.item_document_no == document_no,
                                                Stage3Line.item_profit_center == profit_center)
                       .order_by(Stage3Line.side, Stage3Line.line_id)).all()
    view = lambda line: {"line_id": line.line_id, "paired_with": line.paired_with,  # noqa: E731
                         "amount_paise": line.amount_paise, **line.data}
    names = _names(db, review.reviewed_by if review else None)
    return {**_item_view(item, review, names),
            "sap": [view(line) for line in lines if line.side == "sap"],
            "tracker": [view(line) for line in lines if line.side == "tracker"]}


@router.put("/runs/{run_id}/reviews")
def review_item(run_id: int, body: Review, db: Session = Depends(get_db),
                user: User = Depends(require_roles("maker", "checker"))):
    run = _run(db, run_id)
    if run.state == "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is approved and locked")
    item = db.get(Stage3Item, (run_id, body.document_no, body.profit_center))
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found in this run")
    if body.decision is not None and body.decision not in DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(DECISIONS)}")
    key = svc.target(body.document_no, body.profit_center)
    review = db.get(Stage3Review, (run_id, key))
    before = None if review is None else {"decision": review.decision, "comment": review.comment}
    if review is None:
        review = Stage3Review(run_id=run_id, target=key, reviewed_by=user.id)
        db.add(review)
    review.decision, review.comment = body.decision, body.comment.strip()
    review.reviewed_by, review.reviewed_at = user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage3_item_reviewed", "stage3_run", run_id, target=key, before=before,
                 after={"decision": review.decision, "comment": review.comment})
    db.commit()
    return _item_view(item, review, {user.id: user.display_name})


@router.get("/runs/{run_id}/proposals")
def list_proposals(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _run(db, run_id)
    proposals = db.scalars(select(Stage3Proposal).where(Stage3Proposal.run_id == run_id)
                           .order_by(Stage3Proposal.kind, Stage3Proposal.proposal_id)).all()
    names = _names(db, *(p.decided_by for p in proposals))
    return [_proposal_view(p, names) for p in proposals]


@router.put("/runs/{run_id}/proposals/{proposal_id}")
def decide_proposal(run_id: int, proposal_id: str, body: ProposalDecision, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("maker", "checker"))):
    """Accept or reject a proposed adjustment; the final file's figures are rebuilt with the decisions so far."""
    run = _run(db, run_id)
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}; adjustments can change only on a draft")
    proposal = db.get(Stage3Proposal, (run_id, proposal_id))
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Adjustment not found in this run")
    if body.decision is not None and body.decision not in PROPOSAL_DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(PROPOSAL_DECISIONS)}")
    before = {"decision": proposal.decision, "comment": proposal.comment}
    proposal.decision, proposal.comment = body.decision, body.comment.strip()
    proposal.decided_by, proposal.decided_at = user.id, datetime.now(timezone.utc)
    db.flush()
    svc.refresh_final(db, run)
    audit.record(db, user, "stage3_adjustment_decided", "stage3_run", run_id, proposal=proposal_id, before=before,
                 after={"decision": proposal.decision, "comment": proposal.comment},
                 final_total_paise=run.summary["final"]["total_paise"])
    db.commit()
    return {"proposal": _proposal_view(proposal, {user.id: user.display_name}), "run": _run_view(db, run, full=True)}


@router.post("/runs/{run_id}/submit")
def submit(run_id: int, body: StateChange, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 3, run)
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a draft can be submitted")
    if not run.controls_ok:
        raise HTTPException(status.HTTP_409_CONFLICT, "Control totals do not tie; this run cannot be submitted")
    pending = _pending(db, run_id)
    if pending["items"] or pending["proposals"]:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{pending['items']} manual entry differences and {pending['proposals']} adjustments still "
                            "need a decision")
    run.state, run.submitted_by, run.submitted_at = "submitted", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage3_run_submitted", "stage3_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/approve")
def approve(run_id: int, body: StateChange, db: Session = Depends(get_db),
            user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 3, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}, only a submitted run can be approved")
    if user.id in (run.submitted_by, run.created_by):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The checker must be a different person from the maker")
    run.state, run.approved_by, run.approved_at = "approved", user.id, datetime.now(timezone.utc)
    audit.record(db, user, "stage3_run_approved", "stage3_run", run_id, comment=body.comment)
    db.commit()
    return _run_view(db, run, full=True)


@router.post("/runs/{run_id}/send-back")
def send_back(run_id: int, body: StateChange, db: Session = Depends(get_db),
              user: User = Depends(require_roles("checker"))):
    run = _run(db, run_id)
    close_svc.guard_sign_off(db, 3, run)
    if run.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted run can be sent back")
    if not body.comment.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say why the run is sent back")
    run.state, run.submitted_by, run.submitted_at = "draft", None, None
    audit.record(db, user, "stage3_run_sent_back", "stage3_run", run_id, comment=body.comment.strip())
    db.commit()
    return _run_view(db, run, full=True)


def final_file(db: Session, run: Stage3Run, user: User, built: svc.Built | None = None) -> tuple[str, io.BytesIO]:
    """The final revenue file (file name, contents); audited, the caller commits."""
    built = built or svc.recompute(db, run)
    names = _names(db, run.created_by, run.approved_by)
    buffer = io.BytesIO()
    stats = write_final_revenue(built.final, built.stage3, buffer, run_info={
        "Run": f"stage 3 #{run.id} ({run.state})", "Stage 2 run": f"#{run.stage2_run_id}",
        "Run by": names.get(run.created_by, ""), "Approved by": names.get(run.approved_by, ""),
        "Trackers": ", ".join(f["file_name"] for f in run.summary["totals"]["files"]),
        "Sl.No.": f"{run.start_serial} to {run.summary['final']['end_serial']}",
        "Downloaded by": user.display_name, "Downloaded at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })
    audit.record(db, user, "final_revenue_downloaded", "stage3_run", run.id, rows=stats["rows"],
                 total_paise=stats["total_paise"])
    buffer.seek(0)
    month = datetime.strptime(run.month, "%Y%m").strftime("%b %Y")
    return f"Final revenue {month} run{run.id}.xlsx", buffer


def manual_entries_file(db: Session, run: Stage3Run, user: User,
                        built: svc.Built | None = None) -> tuple[str, io.BytesIO]:
    """Every tracker's lines merged in Finance's template (file name, contents); audited, the caller commits."""
    built = built or svc.recompute(db, run)
    buffer = io.BytesIO()
    stats = write_manual_entries(built.stage3, buffer)
    audit.record(db, user, "manual_entries_downloaded", "stage3_run", run.id, **stats)
    buffer.seek(0)
    month = datetime.strptime(run.month, "%Y%m").strftime("%b %Y")
    return f"Manual entries {month} run{run.id}.xlsx", buffer


@router.get("/runs/{run_id}/final-file")
def download_final_file(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The month's final revenue file (Finance's Book7 layout) with Adjustments, Manual entry reco, Station tie-out
    and Notes sheets."""
    name, buffer = final_file(db, _run(db, run_id), user)
    db.commit()
    return StreamingResponse(buffer, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/runs/{run_id}/manual-entries")
def download_manual_entries(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Every tracker's lines merged into one sheet in Finance's template (also a sheet of the final revenue file)."""
    name, buffer = manual_entries_file(db, _run(db, run_id), user)
    db.commit()
    return StreamingResponse(buffer, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})
