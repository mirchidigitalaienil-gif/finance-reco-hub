"""Bank/SAP vs CMS reconciliation: run a comparison (saved), list saved runs, open one, download its Excel."""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import current_user, require_roles
from app.services import cms_reco as svc

router = APIRouter(prefix="/api/cms-reco", tags=["cms reco"])


@router.get("/defaults")
def defaults(user: User = Depends(require_roles("maker"))):
    """The built-in mapping rules, shown on the Mapping Rules panel."""
    return svc.defaults()


@router.post("/run")
def run(
    mode: str = Form(...),
    settings: str | None = Form(None),
    cms_files: list[UploadFile] = File(...),
    other_files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("maker")),
):
    """Run one comparison, save it, and return everything (rows, drill-down lines) plus its run_id."""
    return svc.run(
        db,
        user,
        mode,
        [(f.filename or "cms.xlsx", f.file) for f in cms_files],
        [(f.filename or "other.xlsx", f.file) for f in other_files],
        settings,
    )


@router.get("/runs")
def list_runs(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return svc.list_runs(db)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return svc.get_run(db, run_id)


@router.get("/runs/{run_id}/excel")
def run_excel(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    path, name = svc.report_path(db, run_id)
    return FileResponse(path, filename=name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
