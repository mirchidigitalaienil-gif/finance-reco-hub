"""Bank statement / SAP GL vs CMS reconciliation, run statelessly.

Nothing here touches the database or the upload store: the files are written to a temporary directory that is
deleted when the request ends, and the result (including the Excel report) goes straight back to the browser.
"""

import base64
import json
import re
import tempfile
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException

from app.config import get_settings
from recon_core.bank import cms_reco as core
from recon_core.bank import sap_reco as sap

MODES = ("bank", "sap")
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


def run(mode: str, cms_files: list[tuple[str, BinaryIO]], other_files: list[tuple[str, BinaryIO]],
        settings_text: str | None) -> dict:
    if mode not in MODES:
        raise _bad("mode must be bank or sap")
    cfg = parse_settings(settings_text)
    config = core.RecoConfig(bank_dc_map=cfg["bank_dc_map"], cms_dc_map=cfg["cms_dc_map"],
                             location_aliases=cfg["location_aliases"], cms_amount_mode=cfg["cms_amount_mode"],
                             date_order=cfg["date_order"] if mode == "sap" else
                             ("DMY" if cfg["date_order"] == "auto" else cfg["date_order"]))
    label = "Bank" if mode == "bank" else "SAP"
    with tempfile.TemporaryDirectory(prefix="cms-reco-") as tmp:  # removed on exit, even on errors
        root = Path(tmp)
        _save(cms_files, root / "cms", "CMS")
        _save(other_files, root / "other", "bank statement" if mode == "bank" else "SAP")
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
    diag = result.diagnostics
    summary_cols = list(result.summary.columns)
    return {
        "mode": mode,
        "left_label": label,
        "config": {"cms_amount_mode": config.cms_amount_mode, "date_order": config.date_order,
                   "auto_alias": cfg["auto_alias"] if mode == "sap" else None},
        "counts": {"left_rows": len(result.bank), "cms_rows": len(result.cms), "groups": len(result.summary),
                   "period_groups": len(result.period) if result.period is not None else 0},
        "warnings": result.warnings,
        "summary_columns": summary_cols,
        "summary": json.loads(result.summary.to_json(orient="records")),
        "period": json.loads(result.period.to_json(orient="records")) if result.period is not None else [],
        "diagnostics": json.loads(diag.to_json(orient="records")),
        "left_lines": _records(result.bank, LEFT_LINE_COLUMNS),
        "cms_lines": _records(result.cms, CMS_LINE_COLUMNS),
        "xlsx_base64": base64.b64encode(xlsx).decode("ascii"),
        "xlsx_name": f"{label}_vs_CMS_reco.xlsx",
    }
