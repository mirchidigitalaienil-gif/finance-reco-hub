"""File uploads for every module: store outside the repo, read once to validate, record totals."""

import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import Upload, User
from app.services import layouts
from recon_core.bank.loaders import load_gl
from recon_core.io.xlsx_reader import ReadProblem, file_sha256
from recon_core.sources.base import Problem, load_source
from recon_core.revenue.mis import mis_masters_from_final_file
from recon_core.revenue.ptoc import load_ptoc
from recon_core.sources.manual_tracker import LABEL as TRACKER_LABEL
from recon_core.sources.manual_tracker import load_tracker
from recon_core.revenue.stage2 import masters_from_working_file, sap_file_summary
from recon_core.sources.revenue import EMSIS, OBR, SAP_REV
from recon_core.validate import check_source, file_summary


def problem_dicts(problems: list[Problem]) -> list[dict]:
    return [asdict(p) for p in problems]


@dataclass
class ReadResult:
    problems: list[Problem]
    summary: dict  # rows, month, net_paise, duration_x100
    layout_id: int | None = None  # bank statements: the layout the file was read with (None = not mapped yet)


@dataclass(frozen=True)
class SourceHandler:
    label: str
    module: str
    read: Callable[[Path, Session], ReadResult]


def _revenue(spec):
    def read(path: Path, db: Session):
        data = load_source(path, spec)
        return ReadResult(data.problems + check_source(data), file_summary(data))
    return read


def _sap_revenue(path: Path, db: Session):
    data = load_source(path, SAP_REV)
    summary = sap_file_summary(data)
    problems = list(data.problems)
    if "unreadable" in summary["periods"]:
        n = summary["periods"]["unreadable"]["lines"]
        problems.append(Problem("warning", f"{n} lines have a Year/Month that is not a SAP period (e.g. 2026/04)"))
    return ReadResult(problems, summary)


def _stage2_working(path: Path, db: Session):
    """Finance's stage 2 working file, read only for its masters (Rev Dump_Final sheet)."""
    _, report = masters_from_working_file(path)
    return ReadResult([], {"rows": report["rows"], "month": None, "net_paise": 0, "duration_x100": 0})


def _ptoc(path: Path, db: Session):
    """SAP's PTOC report (child IO -> Parent IO), uploaded with each stage 2 run."""
    ptoc = load_ptoc(path)
    return ReadResult(ptoc.problems, ptoc.summary())


def _tracker(path: Path, db: Session):
    """A manual entry tracker (stage 3): the template sheet, its revenue (GL 5) lines and their total."""
    tracker = load_tracker(path)
    return ReadResult(tracker.problems, tracker.summary())


def _final_file(path: Path, db: Session):
    """A previous final revenue file (Finance's Book7), read only to seed the MIS masters."""
    _, report = mis_masters_from_final_file(path)
    return ReadResult([], {"rows": report["rows"], "month": None, "net_paise": 0, "duration_x100": 0})


def _gl(path: Path, db: Session):
    data = load_gl(path, check_month=False)  # a week may cross a month end; monthly runs check again
    return ReadResult(data.problems, data.summary())


def _statement(path: Path, db: Session):
    found = layouts.read_statement(db, path)
    return ReadResult(found.problems, found.summary, found.layout_id)


def _hdfc(path: Path, db: Session):  # uploads made before any-bank statements
    found = layouts.read_with(db, path, "hdfc")
    return ReadResult(found.problems, found.summary, found.layout_id)


HANDLERS: dict[str, SourceHandler] = {
    "obr": SourceHandler(OBR.label, "revenue", _revenue(OBR)),
    "emsis": SourceHandler(EMSIS.label, "revenue", _revenue(EMSIS)),
    "sap_revenue": SourceHandler(SAP_REV.label, "revenue", _sap_revenue),
    "stage2_working": SourceHandler("Finance's stage 2 working file (masters)", "revenue", _stage2_working),
    "ptoc": SourceHandler("PTOC report (Parent IO of each child IO)", "revenue", _ptoc),
    "manual_tracker": SourceHandler(TRACKER_LABEL, "revenue", _tracker),
    "final_revenue": SourceHandler("Final revenue file (masters)", "revenue", _final_file),
    "sap_gl": SourceHandler("SAP bank GL line items", "bank", _gl),
    "bank_statement": SourceHandler("Bank statement", "bank", _statement),
    "hdfc": SourceHandler("HDFC bank statement", "bank", _hdfc),
}
STATEMENT_SOURCES = ("bank_statement", "hdfc")


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(name).name)[:120] or "upload"


def store_upload(db: Session, user: User, source: str, file_name: str, stream: BinaryIO) -> Upload:
    handler = HANDLERS.get(source)
    if handler is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown source {source!r}")
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024

    incoming = settings.data_dir / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=incoming, suffix=Path(file_name).suffix.lower(), delete=False) as tmp:
        size = 0
        while chunk := stream.read(1 << 20):
            size += len(chunk)
            if size > limit:
                tmp.close()
                Path(tmp.name).unlink(missing_ok=True)
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                    f"File is larger than {settings.max_upload_mb} MB")
            tmp.write(chunk)
    tmp_path = Path(tmp.name)

    try:
        result = handler.read(tmp_path, db)
    except ReadProblem as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc).replace(tmp_path.name, file_name)) from exc

    sha = file_sha256(tmp_path)
    final_dir = settings.data_dir / "uploads" / datetime.now(timezone.utc).strftime("%Y/%m")
    final_dir.mkdir(parents=True, exist_ok=True)
    final_path = final_dir / f"{sha[:16]}_{source}_{_safe_name(file_name)}"
    if final_path.exists():
        tmp_path.unlink()
    else:
        shutil.move(tmp_path, final_path)

    summary = result.summary
    upload = Upload(
        source=source, file_name=file_name, sha256=sha, stored_path=str(final_path), size_bytes=size,
        rows=summary["rows"], month=summary["month"] or None, net_paise=summary["net_paise"],
        duration_x100=summary["duration_x100"],
        problems=[{**p, "message": p["message"].replace(tmp_path.name, file_name)} for p in problem_dicts(result.problems)],
        layout_id=result.layout_id, uploaded_by=user.id,
    )
    db.add(upload)
    db.flush()
    audit.record(db, user, "upload", "upload", upload.id, source=source, file_name=file_name, sha256=sha,
                 rows=upload.rows, net_paise=upload.net_paise, layout_id=upload.layout_id)
    db.commit()
    return upload


def checked_path(upload: Upload) -> Path:
    """The stored file, verified unchanged since upload."""
    path = Path(upload.stored_path)
    if not path.exists() or file_sha256(path) != upload.sha256:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Stored file for upload {upload.id} is missing or changed")
    return path


def upload_view(upload: Upload) -> dict:
    needs_layout = upload.source == "bank_statement" and upload.layout_id is None
    layout = upload.layout
    return {
        "id": upload.id, "source": upload.source, "label": HANDLERS[upload.source].label,
        "file_name": upload.file_name, "sha256": upload.sha256, "rows": upload.rows,
        "month": upload.month, "net_paise": upload.net_paise, "duration_x100": upload.duration_x100,
        "problems": upload.problems,
        "ok": not needs_layout and not any(p["level"] == "error" for p in upload.problems),
        "needs_layout": needs_layout,
        "layout": None if layout is None else {"id": layout.id, "code": layout.code, "name": layout.name,
                                               "bank": layout.bank, "version": layout.version},
        "uploaded_at": upload.uploaded_at.isoformat() if upload.uploaded_at else None,
    }
