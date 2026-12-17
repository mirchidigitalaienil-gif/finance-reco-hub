"""Bank statement / SAP GL vs CMS reconciliation, with every run saved.

A run is matched in a temporary directory. When it succeeds it is saved: one `cms_runs` row (who, when, counts, the
rules used, the file names) and a folder under DATA_DIR holding the input files, the full result and the Excel report.
A failed run (unreadable file, bad rules) saves nothing.
"""

import gzip
import hashlib
import json
import re
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import CmsRun, User
from recon_core.bank import cms_reco as core
from recon_core.bank import sap_reco as sap

MODES = ("bank", "sap")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_FILES_PER_SIDE = 100
MAX_LINES = 60_000  # row-level audit rows sent to the browser for the drill-down
ALLOWED_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".csv"}
LEFT_LINE_COLUMNS = ["source_file", "source_row", "value_date", "location", "raw_location", "raw_dc_flag", "dc_flag",
                     "amount", "reference_no", "description", "match_key"]
CMS_LINE_COLUMNS = ["source_file", "source_row", "entry_id", "value_date", "location", "raw_location", "raw_dc_flag",
                    "dc_flag", "amount", "counted", "match_key"]


def defaults() -> dict:
    return {
        "bank_dc_map": core.BANK_DC_MAP, "cms_dc_map": core.CMS_DC_MAP, "sap_pk_map": sap.SAP_PK_MAP,
        "location_aliases": {}, "cms_amount_mode": "entry_amount", "cms_amount_modes": list(core.CMS_AMOUNT_MODES),
        "date_order": "auto", "sap_sheets": [], "auto_alias": True, "tolerance": core.RecoConfig().tolerance,
    }


def _bad(message: str) -> HTTPException:
    return HTTPException(422, message)


def _str_map(value, name: str, canonical: tuple[str, ...] | None) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise _bad(f"{name} must be a map of text to text")
    if len(value) > 500:
        raise _bad(f"{name} has too many entries")
    if canonical is not None:
        bad = {v for v in value.values() if v.upper() not in canonical}
        if bad:
            raise _bad(f"{name}: values must be {' or '.join(canonical)} (got {', '.join(sorted(bad))})")
        return {k: v.upper() for k, v in value.items()}
    return value


def parse_settings(text: str | None) -> dict:
    try:
        given = json.loads(text) if text else {}
    except json.JSONDecodeError as exc:
        raise _bad(f"Mapping rules are not valid JSON ({exc.msg})") from exc
    if not isinstance(given, dict):
        raise _bad("Mapping rules must be an object")
    out = defaults()
    flags = (core.CREDIT, core.DEBIT)
    for key in ("bank_dc_map", "cms_dc_map", "sap_pk_map"):
        if key in given:
            out[key] = _str_map(given[key], key, flags)
    if "location_aliases" in given:
        out["location_aliases"] = _str_map(given["location_aliases"], "location_aliases", None)
    if given.get("cms_amount_mode", out["cms_amount_mode"]) not in core.CMS_AMOUNT_MODES:
        raise _bad(f"cms_amount_mode must be one of {', '.join(core.CMS_AMOUNT_MODES)}")
    out["cms_amount_mode"] = given.get("cms_amount_mode", out["cms_amount_mode"])
    if given.get("date_order", "auto") not in ("auto", "DMY", "MDY"):
        raise _bad("date_order must be auto, DMY or MDY")
    out["date_order"] = given.get("date_order", "auto")
    sheets = given.get("sap_sheets", [])
    if not isinstance(sheets, list) or not all(isinstance(x, str) for x in sheets) or len(sheets) > 20:
        raise _bad("sap_sheets must be a list of sheet names")
    out["sap_sheets"] = [x for x in sheets if x.strip()]
    out["auto_alias"] = bool(given.get("auto_alias", True))
    return out


def _save(files: list[tuple[str, BinaryIO]], folder: Path, label: str) -> None:
    if not files:
        raise _bad(f"Add at least one {label} file")
    if len(files) > MAX_FILES_PER_SIDE:
        raise _bad(f"At most {MAX_FILES_PER_SIDE} {label} files at a time")
    limit = get_settings().max_upload_mb * 1024 * 1024
    folder.mkdir(parents=True, exist_ok=True)
    for name, handle in files:
        base = Path(name.replace("\\", "/")).name
        if base.startswith("~$"):
            continue  # Excel lock file
        suffix = Path(base).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise _bad(f"{base}: only .xlsx, .xls and .csv files can be used")
        safe = re.sub(r"[^\w.() &-]", "_", Path(base).stem)[:80].strip() or "file"
        target = folder / f"{safe}{suffix}"
        for copy in range(2, 100):  # same name twice (e.g. from two sub-folders): keep both
            if not target.exists():
                break
            target = folder / f"{safe} ({copy}){suffix}"
        size = 0
        with target.open("wb") as out:
            while chunk := handle.read(1 << 20):
                size += len(chunk)
                if size > limit:
                    raise _bad(f"{base} is larger than {get_settings().max_upload_mb} MB")
                out.write(chunk)
    if not any(folder.iterdir()):
        raise _bad(f"No usable {label} file (Excel lock files starting with ~$ are ignored)")


def _records(frame, columns: list[str]) -> list[dict]:
    return json.loads(frame[columns].to_json(orient="records", date_format="iso"))


def _file_info(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.iterdir()):
        digest = hashlib.sha256()
        with f.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
        out.append({"name": f.name, "size": f.stat().st_size, "sha256": digest.hexdigest()})
    return out


def _compute(mode: str, root: Path, cfg: dict, config) -> tuple[dict, bytes]:
    try:
        if mode == "bank":
            result = core.run_folders(root / "other", root / "cms", config)
        else:
            result = sap.run_folders(root / "other", root / "cms", config, pk_map=cfg["sap_pk_map"],
                                     auto_alias=cfg["auto_alias"], sap_sheets=cfg["sap_sheets"] or None)
    except core.ReadProblem as exc:
        text = str(exc).replace(str(root / "cms"), "the CMS files").replace(str(root / "other"), "the other side's files")
        raise _bad(text) from exc
    xlsx = core.write_excel(result, root / "report.xlsx").read_bytes()
    if len(result.bank) + len(result.cms) > MAX_LINES:
        raise _bad(f"Too many rows ({len(result.bank) + len(result.cms):,}); the limit is {MAX_LINES:,} per run")
    label = "Bank" if mode == "bank" else "SAP"
    diag = result.diagnostics
    return {
        "mode": mode,
        "left_label": label,
        "config": {"cms_amount_mode": config.cms_amount_mode, "date_order": config.date_order,
                   "auto_alias": cfg["auto_alias"] if mode == "sap" else None},
        "counts": {"left_rows": len(result.bank), "cms_rows": len(result.cms), "groups": len(result.summary),
                   "period_groups": len(result.period) if result.period is not None else 0},
        "warnings": result.warnings,
        "summary_columns": list(result.summary.columns),
        "summary": json.loads(result.summary.to_json(orient="records")),
        "period": json.loads(result.period.to_json(orient="records")) if result.period is not None else [],
        "diagnostics": json.loads(diag.to_json(orient="records")),
        "left_lines": _records(result.bank, LEFT_LINE_COLUMNS),
        "cms_lines": _records(result.cms, CMS_LINE_COLUMNS),
        "xlsx_name": f"{label}_vs_CMS_reco.xlsx",
    }, xlsx


def _date_span(summary: list[dict]) -> tuple[str | None, str | None]:
    dates = [r["Value Date"] for r in summary if isinstance(r.get("Value Date"), str) and DATE_RE.match(r["Value Date"])]
    return (min(dates), max(dates)) if dates else (None, None)


def _status_counts(summary: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in summary:
        out[r["Status"]] = out.get(r["Status"], 0) + 1
    return out


def run(db: Session, user: User, mode: str, cms_files: list[tuple[str, BinaryIO]],
        other_files: list[tuple[str, BinaryIO]], settings_text: str | None) -> dict:
    """Match the files and save the run. Returns the full result plus run_id and created_at."""
    if mode not in MODES:
        raise _bad("mode must be bank or sap")
    cfg = parse_settings(settings_text)
    config = core.RecoConfig(bank_dc_map=cfg["bank_dc_map"], cms_dc_map=cfg["cms_dc_map"],
                             location_aliases=cfg["location_aliases"], cms_amount_mode=cfg["cms_amount_mode"],
                             date_order=cfg["date_order"] if mode == "sap" else
                             ("DMY" if cfg["date_order"] == "auto" else cfg["date_order"]))
    with tempfile.TemporaryDirectory(prefix="cms-reco-") as tmp:  # removed on exit, even on errors
        root = Path(tmp)
        _save(cms_files, root / "cms", "CMS")
        _save(other_files, root / "other", "bank statement" if mode == "bank" else "SAP")
        payload, xlsx = _compute(mode, root, cfg, config)
        date_from, date_to = _date_span(payload["summary"])
        counts = dict(payload["counts"], by_status=_status_counts(payload["summary"]))
        row = CmsRun(mode=mode, folder="", date_from=date_from, date_to=date_to, counts=counts,
                     warnings=payload["warnings"], config=cfg, cms_files=_file_info(root / "cms"),
                     other_files=_file_info(root / "other"), created_by=user.id)
        db.add(row)
        db.flush()
        # The random part keeps a fresh folder even if ids are ever reused (e.g. after restoring an older backup).
        row.folder = f"cms_runs/{row.id:06d}-{secrets.token_hex(4)}"
        target = get_settings().data_dir / row.folder
        try:
            shutil.copytree(root / "cms", target / "inputs" / "cms")
            shutil.copytree(root / "other", target / "inputs" / "other")
            (target / "report.xlsx").write_bytes(xlsx)
            with gzip.open(target / "result.json.gz", "wt", encoding="utf-8") as out:
                json.dump(payload, out)
            audit.record(db, user, "cms_reco_run", "cms_run", row.id, mode=mode, counts=counts,
                         cms_files=[f["name"] for f in row.cms_files], other_files=[f["name"] for f in row.other_files])
            db.commit()
        except Exception:
            db.rollback()
            shutil.rmtree(target, ignore_errors=True)
            raise
        db.refresh(row)
    return {**_view(row, {user.id: user.display_name}), **payload, "run_id": row.id}


def _view(row: CmsRun, names: dict[int, str]) -> dict:
    return {"id": row.id, "mode": row.mode, "left_label": "Bank" if row.mode == "bank" else "SAP",
            "date_from": row.date_from, "date_to": row.date_to, "counts": row.counts, "warnings": row.warnings,
            "cms_files": row.cms_files, "other_files": row.other_files, "created_at": row.created_at.isoformat(),
            "created_by": names.get(row.created_by, "")}


def _names(db: Session) -> dict[int, str]:
    return {u.id: u.display_name for u in db.scalars(select(User))}


def list_runs(db: Session) -> list[dict]:
    names = _names(db)
    return [_view(r, names) for r in db.scalars(select(CmsRun).order_by(CmsRun.created_at.desc(), CmsRun.id.desc()))]


def get_run(db: Session, run_id: int) -> dict:
    row = db.get(CmsRun, run_id)
    if row is None:
        raise HTTPException(404, "That CMS reconciliation does not exist")
    path = get_settings().data_dir / row.folder / "result.json.gz"
    if not path.is_file():
        raise HTTPException(410, "The saved result for this run is no longer on the server")
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        payload = json.load(handle)
    return {**_view(row, _names(db)), **payload, "run_id": row.id}


def report_path(db: Session, run_id: int) -> tuple[Path, str]:
    row = db.get(CmsRun, run_id)
    if row is None:
        raise HTTPException(404, "That CMS reconciliation does not exist")
    path = get_settings().data_dir / row.folder / "report.xlsx"
    if not path.is_file():
        raise HTTPException(410, "The Excel report for this run is no longer on the server")
    return path, f"{'Bank' if row.mode == 'bank' else 'SAP'}_vs_CMS_reco_{row.id}.xlsx"
