"""Bank vs CMS / SAP vs CMS reconciliation screen. Stateless: no database, no stored uploads."""

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.models import User
from app.security import require_roles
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
    user: User = Depends(require_roles("maker")),
):
    """Run one comparison and return everything (rows, drill-down lines, Excel report) in the response."""
    return svc.run(
        mode,
        [(f.filename or "cms.xlsx", f.file) for f in cms_files],
        [(f.filename or "other.xlsx", f.file) for f in other_files],
        settings,
    )
