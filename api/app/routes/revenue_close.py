"""Revenue close: one page per month that runs stages 1-3 as their files arrive, with one sign-off."""

import io
import zipfile
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.models import RevenueClose, Run, Stage2Run, Stage3Run, User
from app.routes import revenue_stage2 as stage2_routes
from app.routes import revenue_stage3 as stage3_routes
from app.routes import runs as stage1_routes
from app.security import current_user, require_roles
from app.services import revenue_close as svc
from app.services import revenue_stage3 as stage3_svc

router = APIRouter(prefix="/api/revenue/close", tags=["revenue close"])

MONTH = Path(..., pattern=r"^\d{4}(0[1-9]|1[0-2])$")


class NewClose(BaseModel):
    month: str = Field(pattern=r"^\d{4}(0[1-9]|1[0-2])$")


class Attach(BaseModel):
    slot: str = Field(pattern="^(obr|emsis|sap|ptoc|trackers)$")
    upload_id: int | None = None
    upload_ids: list[int] = Field(default_factory=list, max_length=50)  # trackers: several at once


class Settings(BaseModel):
    tolerance_rupees: float = Field(ge=0, le=100_000)
    start_serial: int | None = Field(None, ge=1)


class StateChange(BaseModel):
    comment: str = Field("", max_length=2000)


@router.get("")
def list_closes(db: Session = Depends(get_db), user: User = Depends(current_user)):
    closes = db.scalars(select(RevenueClose).order_by(RevenueClose.month.desc())).all()
    return [svc.view(db, c, full=False) for c in closes]


@router.post("")
def start(body: NewClose, db: Session = Depends(get_db), user: User = Depends(require_roles("maker"))):
    return svc.view(db, svc.start(db, user, body.month))


@router.get("/{month}")
def get_close(month: str = MONTH, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return svc.view(db, svc.get(db, month))


@router.put("/{month}/files")
def attach(body: Attach, month: str = MONTH, db: Session = Depends(get_db),
           user: User = Depends(require_roles("maker"))):
    ids = body.upload_ids or ([body.upload_id] if body.upload_id is not None else [])
    if not ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the uploaded file")
    close = svc.attach(db, user, svc.get(db, month, lock=True), body.slot, ids)
    return svc.view(db, close)


@router.delete("/{month}/trackers/{upload_id}")
def remove_tracker(upload_id: int, month: str = MONTH, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("maker"))):
    return svc.view(db, svc.remove_tracker(db, user, svc.get(db, month, lock=True), upload_id))


@router.put("/{month}/settings")
def change_settings(body: Settings, month: str = MONTH, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("maker"))):
    close = svc.change_settings(db, user, svc.get(db, month, lock=True), round(body.tolerance_rupees * 100),
                                body.start_serial)
    return svc.view(db, close)


@router.post("/{month}/stages/{stage}/run")
def run_again(stage: int = Path(..., ge=1, le=3), month: str = MONTH, db: Session = Depends(get_db),
              user: User = Depends(require_roles("maker"))):
    return svc.view(db, svc.run_again(db, user, svc.get(db, month, lock=True), stage))


@router.post("/{month}/submit")
def submit(body: StateChange, month: str = MONTH, db: Session = Depends(get_db),
           user: User = Depends(require_roles("maker"))):
    return svc.view(db, svc.submit(db, user, svc.get(db, month, lock=True), body.comment))


@router.post("/{month}/approve")
def approve(body: StateChange, month: str = MONTH, db: Session = Depends(get_db),
            user: User = Depends(require_roles("checker"))):
    return svc.view(db, svc.approve(db, user, svc.get(db, month, lock=True), body.comment))


@router.post("/{month}/send-back")
def send_back(body: StateChange, month: str = MONTH, db: Session = Depends(get_db),
              user: User = Depends(require_roles("checker"))):
    return svc.view(db, svc.send_back(db, user, svc.get(db, month, lock=True), body.comment))


@router.get("/{month}/pack")
def download_pack(month: str = MONTH, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Every file the month produces, in one zip: stage 1 and stage 2 workbooks, the Final EMSIS, the Rev Dump
    Final, the final revenue file and the merged manual entries."""
    close = svc.get(db, month)
    files: list[tuple[str, io.BytesIO]] = []
    if close.stage1_run_id:
        run = db.get(Run, close.stage1_run_id)
        files += [stage1_routes.excel_file(db, run, user), stage1_routes.final_emsis_file(db, run, user)]
    if close.stage2_run_id:
        run = db.get(Stage2Run, close.stage2_run_id)
        files += [stage2_routes.excel_file(db, run, user), stage2_routes.rev_dump_final_file(db, run, user)]
    if close.stage3_run_id:
        run = db.get(Stage3Run, close.stage3_run_id)
        built = stage3_svc.recompute(db, run)
        files += [stage3_routes.final_file(db, run, user, built),
                  stage3_routes.manual_entries_file(db, run, user, built)]
    if not files:
        raise HTTPException(status.HTTP_409_CONFLICT, "No stage has run yet for this month")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content.getvalue())
    audit.record(db, user, "revenue_close_pack_downloaded", "revenue_close", close.id, month=month,
                 files=[name for name, _ in files])
    db.commit()
    buffer.seek(0)
    label = datetime.strptime(month, "%Y%m").strftime("%b %Y")
    return StreamingResponse(buffer, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="Revenue close {label} ({close.state}).zip"'})
