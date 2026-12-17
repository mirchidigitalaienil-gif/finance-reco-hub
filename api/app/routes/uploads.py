from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Upload, User
from app.security import current_user, require_roles
from app.services.uploads import store_upload, upload_view

router = APIRouter(prefix="/api/uploads", tags=["uploads"])


@router.post("")
def upload_file(
    source: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("maker")),
):
    upload = store_upload(db, user, source, file.filename or "upload", file.file)
    return upload_view(upload)


@router.get("")
def list_uploads(source: str | None = None, limit: int = 20, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    query = select(Upload).order_by(Upload.id.desc()).limit(min(limit, 100))
    if source:
        query = query.where(Upload.source == source)
    return [upload_view(u) for u in db.scalars(query)]
