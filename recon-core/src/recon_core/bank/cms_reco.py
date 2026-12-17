"""Bank statement (cumulative) vs CMS folder reconciliation. Phase 1: standalone, nothing else imports it.

Both sides are folders of .xlsx / .xls / .csv files. Each side is normalised to rows of
(value_date, location, dc_flag, amount), grouped on that key, outer-merged and classified:
Matched / Amount Mismatch / Bank Only / CMS Only.

The functions are pure (frames in, frames out) apart from the explicit file readers/writer, so they can be
wired into the app later. Needs pandas + openpyxl (and xlrd for legacy .xls files).
"""

from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------- configuration

CREDIT, DEBIT, UNMAPPED = "CREDIT", "DEBIT", "UNMAPPED"
CORPORATE = "CORPORATE"
INVALID_DATE = "INVALID_DATE"

# Raw label (upper-cased, stripped) -> canonical flag. Kept apart on purpose: the two systems use different codes.
BANK_DC_MAP: dict[str, str] = {
    "CR": CREDIT, "C": CREDIT, "CREDIT": CREDIT,
    "DR": DEBIT, "D": DEBIT, "DEBIT": DEBIT,
}
CMS_DC_MAP: dict[str, str] = {
    "C": CREDIT, "CR": CREDIT, "CREDIT": CREDIT,
    "D": DEBIT, "DR": DEBIT, "DEBIT": DEBIT,
}
CMS_AMOUNT_MODES = ("entry_amount", "entry_amount_deduped", "instrument_amount")

BANK_COLUMNS = ["Transaction Date", "Transaction Description", "Transaction Amount", "Debit / Credit",
                "Reference No.", "Value Date", "Transaction Branch", "Running Balance"]
CMS_COLUMNS = ["band_id", "entry_id", "type_of_entry", "debit_credit_flag", "entry_amount", "value_date",
               "posting_date", "product_code", "pickup_location", "pickup_point", "pickup_date",
               "deposit_slip_number", "deposit_date", "deposit_amount", "number_of_instruments",
               "deposit_remarks", "instrument_number", "drawee_bank", "clearing_location",
               "instrument_amount", "instrument_date", "drawer_name", "return_reason_remarks",
               "Location"]  # optional: a clean city column some teams add next to pickup_location

HEADER_SCAN_ROWS = 60
FILE_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".csv"}
SAMPLE_LIMIT = 5


@dataclass
class RecoConfig:
    bank_dc_map: dict[str, str] = field(default_factory=lambda: dict(BANK_DC_MAP))
    cms_dc_map: dict[str, str] = field(default_factory=lambda: dict(CMS_DC_MAP))
    location_aliases: dict[str, str] = field(default_factory=dict)  # e.g. {"BKC": "MUMBAI"}; applied to both sides
    cms_amount_mode: str = "entry_amount"
    tolerance: float = 0.01
    date_order: str = "DMY"  # "DMY" | "MDY" | "auto" (decide per file from values such as 11/13/2026)

    def __post_init__(self):
        if self.cms_amount_mode not in CMS_AMOUNT_MODES:
            raise ValueError(f"cms_amount_mode must be one of {CMS_AMOUNT_MODES}, got {self.cms_amount_mode!r}")


# ---------------------------------------------------------------- scalar normalisers

def _canon(name) -> str:
    """Header comparison key: 'Debit / Credit' -> 'debitcredit', 'type_of_enrty' -> 'typeofenrty'."""
    return re.sub(r"[^a-z0-9]+", "", str(name).lower()) if name is not None else ""


def _blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and value != value:
        return True
    return str(value).strip().lower() in {"", "nan", "none", "null", "nat"}


def normalize_location(value, aliases: dict[str, str] | None = None) -> str:
    """Upper-case, trim, collapse spaces/hyphens/underscores; blank -> CORPORATE; then apply aliases."""
    if _blank(value):
        return CORPORATE
    text = re.sub(r"[\s\-_]+", " ", str(value).upper()).strip()
    if not text:
        return CORPORATE
    if aliases:
        table = {re.sub(r"[\s\-_]+", " ", str(k).upper()).strip(): re.sub(r"[\s\-_]+", " ", str(v).upper()).strip()
                 for k, v in aliases.items()}
        text = table.get(text, text)
    return text or CORPORATE


def normalize_flag(value, mapping: dict[str, str]) -> tuple[str, str]:
    """-> (canonical flag or UNMAPPED, raw label as seen)."""
    raw = "" if _blank(value) else str(value).strip()
    table = {re.sub(r"[\s.]+", "", k.upper()): v for k, v in mapping.items()}
    return table.get(re.sub(r"[\s.]+", "", raw.upper()), UNMAPPED), raw


_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y", "%Y-%m-%d", "%Y/%m/%d",
                 "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%b/%Y", "%d-%B-%Y", "%d %B %Y")
_TIME_TAIL = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*(AM|PM)?$", re.I)


_MDY_FORMATS = ("%m-%d-%Y", "%m/%d/%Y", "%m.%d.%Y", "%m-%d-%y", "%m/%d/%y")
_NUMERIC_DATE = re.compile(r"^\s*(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{2,4}")


def detect_date_order(values) -> str | None:
    """'DMY' if any text date has a day above 12 first, 'MDY' if it has one second, None if undecidable/conflicting."""
    dmy = mdy = False
    for v in values:
        m = _NUMERIC_DATE.match(v) if isinstance(v, str) else None
        if m:
            dmy |= int(m.group(1)) > 12
            mdy |= int(m.group(2)) > 12
    return "DMY" if dmy and not mdy else "MDY" if mdy and not dmy else None


def parse_date(value, order: str = "DMY") -> str | None:
    """Indian DD-MM-YYYY / DD/MM/YYYY text (or MM/DD/YYYY with order='MDY'), ISO text, real dates and Excel
    serials -> 'YYYY-MM-DD' (None if unreadable)."""
    if _blank(value):
        return None
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):  # Excel serial (a bare 8-digit YYYYMMDD is also accepted)
        number = float(text)
        if re.fullmatch(r"\d{8}", text):
            try:
                return datetime.strptime(text, "%Y%m%d").strftime("%Y-%m-%d")
            except ValueError:
                pass
        if 1 <= number < 2958466:
            return (datetime(1899, 12, 30) + timedelta(days=int(number))).strftime("%Y-%m-%d")
        return None
    text = _TIME_TAIL.sub("", text).strip()
    formats = (_MDY_FORMATS + _DATE_FORMATS[5:]) if order == "MDY" else _DATE_FORMATS
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_amount(value) -> float | None:
    """'1,23,456.50' / '(500)' / 12.5 -> float rounded to paise; None if blank or unreadable."""
    if _blank(value):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    text = str(value).strip().replace(",", "").replace("₹", "").replace("Rs.", "").strip()
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    try:
        number = float(text)
    except ValueError:
        return None
    return round(-number if negative else number, 2)


def _id_text(value) -> str:
    if _blank(value):
        return ""
    text = str(value).strip()
    return text[:-2] if re.fullmatch(r"\d+\.0", text) else text


# ---------------------------------------------------------------- file reading

class ReadProblem(ValueError):
    """A file could not be used; the message is shown as is."""


def list_files(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    if not folder.is_dir():
        raise ReadProblem(f"not a folder: {folder}")
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in FILE_SUFFIXES)


def _csv_rows(path: Path) -> list[list]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            with path.open(newline="", encoding=encoding) as handle:
                return [row for row in csv.reader(handle)]
        except UnicodeDecodeError:
            continue
    raise ReadProblem(f"{path.name}: cannot decode as text")


def _sheets(path: Path) -> list[tuple[str, list[list]]]:
    if path.suffix.lower() == ".csv":
        return [("csv", _csv_rows(path))]
    try:
        book = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
    except Exception as exc:
        raise ReadProblem(f"{path.name}: cannot open as a spreadsheet ({exc})") from exc
    return [(name, frame.values.tolist()) for name, frame in book.items()]


def _find_header(rows: list[list], keys: list[str]) -> int | None:
    for index, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        cells = {_canon(c) for c in row if not _blank(c)}
        if all(k in cells for k in keys):
            return index
    return None


def read_table(path: Path, header_keys: list[str], columns: list[str], aliases: dict[str, str],
               sheets: list[str] | None = None) -> pd.DataFrame:
    """Rows of every sheet that holds the header keys, under the standard `columns` (missing ones -> None).
    Adds source_file, source_sheet and source_row (1-based spreadsheet row)."""
    wanted = {_canon(c): c for c in columns}
    wanted.update({_canon(k): v for k, v in aliases.items()})
    keys = [_canon(k) for k in header_keys]
    frames = []
    only = {x.strip().lower() for x in sheets} if sheets else None
    for sheet, rows in _sheets(path):
        if only is not None and sheet.strip().lower() not in only:
            continue
        top = _find_header(rows, keys)
        if top is None:
            continue
        header = rows[top]
        index = {}  # standard column -> position
        for position, cell in enumerate(header):
            standard = wanted.get(_canon(cell))
            if standard and standard not in index:
                index[standard] = position
        records = []
        for offset, row in enumerate(rows[top + 1:], start=top + 2):
            if all(_blank(c) for c in row):
                continue
            record = {col: (row[index[col]] if col in index and index[col] < len(row) else None) for col in columns}
            record.update(source_file=path.name, source_sheet=sheet, source_row=offset)
            records.append(record)
        frames.append(pd.DataFrame(records, columns=columns + ["source_file", "source_sheet", "source_row"]))
    if not frames:
        raise ReadProblem(f"{path.name}: no header row with {', '.join(header_keys)} found in the first "
                          f"{HEADER_SCAN_ROWS} rows")
    return pd.concat(frames, ignore_index=True)


def read_bank_file(path: str | Path) -> pd.DataFrame:
    return read_table(Path(path), ["Value Date", "Transaction Amount"], BANK_COLUMNS, {})


def read_cms_file(path: str | Path) -> pd.DataFrame:
    return read_table(Path(path), ["value_date", "entry_amount"], CMS_COLUMNS,
                      {"type_of_enrty": "type_of_entry"})  # the export misspells it


def read_folder(folder: str | Path, reader) -> tuple[pd.DataFrame, list[dict]]:
    """-> (all rows, per-file issues). Unreadable files are reported, not fatal; no readable file at all is."""
    frames, issues = [], []
    files = list_files(folder)
    for path in files:
        try:
            frames.append(reader(path))
        except ReadProblem as exc:
            issues.append({"file": path.name, "problem": str(exc)})
    if not frames:
        detail = "; ".join(i["problem"] for i in issues) or "no .xlsx/.xls/.csv files"
        raise ReadProblem(f"nothing readable in {folder}: {detail}")
    return pd.concat(frames, ignore_index=True), issues


# ---------------------------------------------------------------- normalisation

def normalize_bank(raw: pd.DataFrame, config: RecoConfig | None = None) -> pd.DataFrame:
    config = config or RecoConfig()
    out = pd.DataFrame(index=raw.index)
    flags = [normalize_flag(v, config.bank_dc_map) for v in raw["Debit / Credit"]]
    out["source_file"] = raw["source_file"]
    out["source_row"] = raw["source_row"]
    out["raw_location"] = raw["Transaction Branch"].map(lambda v: "" if _blank(v) else str(v).strip())
    out["raw_dc_flag"] = [f[1] for f in flags]
    out["dc_flag"] = [f[0] for f in flags]
    out["value_date"] = [parse_date(v, resolve_date_order(config, raw["Value Date"])) or INVALID_DATE
                         for v in raw["Value Date"]]
    out["location"] = [normalize_location(v, config.location_aliases) for v in raw["Transaction Branch"]]
    parsed = [parse_amount(v) for v in raw["Transaction Amount"]]
    out["amount_ok"] = [p is not None for p in parsed]
    out["amount"] = [0.0 if p is None else p for p in parsed]
    out["reference_no"] = raw["Reference No."].map(_id_text)
    out["description"] = raw["Transaction Description"].map(lambda v: "" if _blank(v) else str(v).strip())
    out["match_key"] = _match_key(out)
    return out.reset_index(drop=True)


def resolve_date_order(config: RecoConfig, *columns) -> str:
    if config.date_order in ("DMY", "MDY"):
        return config.date_order
    return detect_date_order([v for col in columns for v in col]) or "DMY"


def cms_location_values(raw: pd.DataFrame) -> pd.Series:
    """The optional clean `Location` column when filled, else pickup_location."""
    if "Location" not in raw:
        return raw["pickup_location"]
    return raw["Location"].where(~raw["Location"].map(_blank), raw["pickup_location"])


_MANGLED_ID = re.compile(r"^\d(\.\d+)?E\+\d+$", re.I)  # Excel turned an id into 2.61102E+11


def normalize_cms(raw: pd.DataFrame, config: RecoConfig | None = None) -> pd.DataFrame:
    config = config or RecoConfig()
    order = resolve_date_order(config, raw["value_date"])
    out = pd.DataFrame(index=raw.index)
    flags = [normalize_flag(v, config.cms_dc_map) for v in raw["debit_credit_flag"]]
    out["source_file"] = raw["source_file"]
    out["source_row"] = raw["source_row"]
    out["entry_id"] = raw["entry_id"].map(_id_text)
    out["entry_id_mangled"] = out["entry_id"].map(lambda v: bool(_MANGLED_ID.match(v)))
    out.loc[out["entry_id_mangled"], "entry_id"] = ""  # unusable as a key: never treated as a repeat
    out["number_of_instruments"] = [parse_amount(v) for v in raw["number_of_instruments"]]
    places = cms_location_values(raw)
    out["raw_location"] = places.map(lambda v: "" if _blank(v) else str(v).strip())
    out["raw_dc_flag"] = [f[1] for f in flags]
    out["dc_flag"] = [f[0] for f in flags]
    out["value_date"] = [parse_date(v, order) or INVALID_DATE for v in raw["value_date"]]
    out["location"] = [normalize_location(v, config.location_aliases) for v in places]
    entry = [parse_amount(v) for v in raw["entry_amount"]]
    instrument = [parse_amount(v) for v in raw["instrument_amount"]]
    out["entry_amount"] = [0.0 if v is None else v for v in entry]
    out["instrument_amount"] = [0.0 if v is None else v for v in instrument]

    has_id = out["entry_id"] != ""
    repeat = has_id & out.duplicated("entry_id", keep="first")
    mode = config.cms_amount_mode
    if mode == "entry_amount":
        out["counted"] = True
        out["amount"] = out["entry_amount"]
        out["amount_ok"] = [v is not None for v in entry]
    elif mode == "entry_amount_deduped":
        out["counted"] = ~repeat
        out["amount"] = out["entry_amount"].where(out["counted"], 0.0)
        out["amount_ok"] = [v is not None for v in entry]
    else:
        out["counted"] = True
        out["amount"] = out["instrument_amount"]
        out["amount_ok"] = [v is not None for v in instrument]
    out["repeated_entry_id"] = repeat | (has_id & out.duplicated("entry_id", keep="last"))
    out["match_key"] = _match_key(out)
    return out.reset_index(drop=True)


def _match_key(frame: pd.DataFrame) -> pd.Series:
    return (frame["value_date"].astype(str) + "|" + frame["location"].astype(str) + "|" + frame["dc_flag"].astype(str))


# ---------------------------------------------------------------- reconciliation

KEY = ["value_date", "location", "dc_flag"]
SUMMARY_COLUMNS = ["Value Date", "Location", "Normalized Flag", "Bank Raw Flags", "CMS Raw Flags", "Bank Total",
                   "CMS Total", "Variance", "Status", "Bank Entry Count", "CMS Entry Count", "Sample Ref Nos",
                   "Sample CMS Entry IDs"]
MATCHED, MISMATCH, BANK_ONLY, CMS_ONLY = "Matched", "Amount Mismatch", "Bank Only", "CMS Only"


def _join(values, limit=None) -> str:
    seen = []
    for v in values:
        if v != "" and v not in seen:
            seen.append(v)
    return ", ".join(seen[:limit] if limit else seen)


def _aggregate(frame: pd.DataFrame, id_column: str, prefix: str, counted: pd.Series | None = None) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=KEY + [f"{prefix}_total", f"{prefix}_count", f"{prefix}_flags", f"{prefix}_ids"])
    frame = frame.assign(_counted=True if counted is None else counted)
    rows = []
    for key, group in frame.groupby(KEY, sort=True):
        rows.append({**dict(zip(KEY, key)),
                     f"{prefix}_total": round(group["amount"].sum(), 2),
                     f"{prefix}_count": int(group["_counted"].sum()),
                     f"{prefix}_flags": _join(sorted(group["raw_dc_flag"].replace("", "(blank)").unique())),
                     f"{prefix}_ids": _join(group[id_column], SAMPLE_LIMIT)})
    return pd.DataFrame(rows)


def reconcile(bank: pd.DataFrame, cms: pd.DataFrame, config: RecoConfig | None = None) -> pd.DataFrame:
    """Normalised bank + CMS rows -> Location_Date_Summary frame (one row per date/location/flag)."""
    config = config or RecoConfig()
    b = _aggregate(bank, "reference_no", "bank")
    c = _aggregate(cms, "entry_id", "cms", cms["counted"] if "counted" in cms else None)
    merged = b.merge(c, on=KEY, how="outer", indicator=True)
    for col in ("bank_total", "cms_total"):
        merged[col] = merged[col].fillna(0.0)
    for col in ("bank_count", "cms_count"):
        merged[col] = merged[col].fillna(0).astype(int)
    for col in ("bank_flags", "cms_flags", "bank_ids", "cms_ids"):
        merged[col] = merged[col].fillna("")
    merged["variance"] = (merged["bank_total"] - merged["cms_total"]).round(2)

    def status(row):
        if row["_merge"] == "left_only":
            return BANK_ONLY
        if row["_merge"] == "right_only":
            return CMS_ONLY
        return MATCHED if abs(row["variance"]) <= config.tolerance + 1e-9 else MISMATCH

    merged["status"] = merged.apply(status, axis=1) if len(merged) else pd.Series(dtype=str)
    out = pd.DataFrame({
        "Value Date": merged["value_date"], "Location": merged["location"], "Normalized Flag": merged["dc_flag"],
        "Bank Raw Flags": merged["bank_flags"], "CMS Raw Flags": merged["cms_flags"],
        "Bank Total": merged["bank_total"], "CMS Total": merged["cms_total"], "Variance": merged["variance"],
        "Status": merged["status"], "Bank Entry Count": merged["bank_count"], "CMS Entry Count": merged["cms_count"],
        "Sample Ref Nos": merged["bank_ids"], "Sample CMS Entry IDs": merged["cms_ids"]})
    return out.sort_values(["Value Date", "Location", "Normalized Flag"]).reset_index(drop=True)


# ---------------------------------------------------------------- diagnostics

def diagnostics(bank: pd.DataFrame, cms: pd.DataFrame, config: RecoConfig, file_issues: list[dict] | None = None
                ) -> tuple[pd.DataFrame, list[str]]:
    """-> (Diagnostics frame with Section/Item/Detail rows, list of warning lines for the terminal)."""
    rows: list[tuple[str, str, str]] = []
    warnings: list[str] = []

    def add(section, item, detail=""):
        rows.append((section, str(item), str(detail)))

    for issue in file_issues or []:
        add("Skipped files", issue["file"], issue["problem"])
        warnings.append(f"SKIPPED FILE {issue['file']}: {issue['problem']}")

    for side, frame, mapping in (("Bank", bank, config.bank_dc_map), ("CMS", cms, config.cms_dc_map)):
        counts = frame["raw_dc_flag"].replace("", "(blank)").value_counts()
        for flag, n in counts.items():
            add(f"{side} raw flags seen", flag, f"{n} rows")
        unmapped = frame[frame["dc_flag"] == UNMAPPED]
        for flag, n in unmapped["raw_dc_flag"].replace("", "(blank)").value_counts().items():
            add(f"{side} UNMAPPED flags", flag, f"{n} rows (kept under flag {UNMAPPED}; add to {side.upper()}_DC_MAP)")
            warnings.append(f"UNMAPPED {side} Debit/Credit flag {flag!r}: {n} rows")
        bad_dates = int((frame["value_date"] == INVALID_DATE).sum())
        if bad_dates:
            add(f"{side} unreadable value dates", f"{bad_dates} rows", f"grouped under {INVALID_DATE}")
            warnings.append(f"{side}: {bad_dates} rows with unreadable value date")
        bad_amounts = int((~frame["amount_ok"]).sum())
        if bad_amounts:
            add(f"{side} unreadable amounts", f"{bad_amounts} rows", "counted as 0")
            warnings.append(f"{side}: {bad_amounts} rows with blank/unreadable amount")

    bank_locs, cms_locs = set(bank["location"]), set(cms["location"])
    for loc in sorted(bank_locs - cms_locs):
        close = difflib.get_close_matches(loc, sorted(cms_locs - bank_locs), n=1, cutoff=0.6)
        add("Locations only in Bank", loc, f"possible CMS match: {close[0]}" if close else "")
    for loc in sorted(cms_locs - bank_locs):
        close = difflib.get_close_matches(loc, sorted(bank_locs - cms_locs), n=1, cutoff=0.6)
        add("Locations only in CMS", loc, f"possible Bank match: {close[0]}" if close else "")

    if "entry_id_mangled" in cms and cms["entry_id_mangled"].any():
        n = int(cms["entry_id_mangled"].sum())
        add("CMS mangled entry_id", f"{n} rows", "ids like 2.61102E+11 (Excel scientific notation) ignored for duplicate checks")
        warnings.append(f"CMS: {n} entry_id values are mangled by Excel (2.61102E+11 style); not used as keys")
    if "entry_id_mangled" in cms and cms["entry_id_mangled"].any():
        n = int(cms["entry_id_mangled"].sum())
        add("CMS mangled entry_id", f"{n} rows", "ids like 2.61102E+11 (Excel scientific notation) ignored for duplicate checks")
        warnings.append(f"CMS: {n} entry_id values are mangled by Excel (2.61102E+11 style); not used as keys")
    repeated = cms[cms["repeated_entry_id"]] if "repeated_entry_id" in cms else cms.iloc[0:0]
    multi = repeated[(repeated["number_of_instruments"] > 1)]
    for entry_id, group in repeated.groupby("entry_id"):
        same_amount = group["entry_amount"].nunique() == 1
        add("CMS repeated entry_id", entry_id,
            f"{len(group)} rows; entry_amount {'REPEATED' if same_amount else 'varies'} "
            f"({', '.join(map(str, group['entry_amount'].unique()[:3]))}); "
            f"instruments {', '.join(map(str, group['number_of_instruments'].dropna().unique()[:3]))}")
    if len(repeated):
        ids = multi["entry_id"].nunique()
        message = (f"CMS: {repeated['entry_id'].nunique()} entry_id values repeat across rows "
                   f"({ids} with number_of_instruments > 1). cms_amount_mode={config.cms_amount_mode!r}")
        if config.cms_amount_mode == "entry_amount":
            message += " - entry_amount may be DOUBLE COUNTED; compare with 'entry_amount_deduped'"
        warnings.append(message)
    return pd.DataFrame(rows, columns=["Section", "Item", "Detail"]), warnings


# ---------------------------------------------------------------- orchestration & output

@dataclass
class RecoResult:
    summary: pd.DataFrame
    exceptions: pd.DataFrame
    diagnostics: pd.DataFrame
    bank: pd.DataFrame
    cms: pd.DataFrame
    warnings: list[str]
    config: RecoConfig
    bank_label: str = "Bank"
    period: pd.DataFrame | None = None  # Location_Period_Summary: totals per location + flag over all dates

    def counts(self) -> pd.DataFrame:
        statuses = [MATCHED, MISMATCH, BANK_ONLY, CMS_ONLY]
        grouped = self.summary.groupby("Status").agg(Rows=("Status", "size"), Bank=("Bank Total", "sum"),
                                                     CMS=("CMS Total", "sum"), Variance=("Variance", "sum"))
        grouped = grouped.reindex(statuses).fillna(0)
        grouped["Rows"] = grouped["Rows"].astype(int)
        return grouped.round(2)


def period_summary(summary: pd.DataFrame, side: str = "Bank", tolerance: float = 0.01) -> pd.DataFrame:
    """Second view of the date summary: totals per Location + Flag across ALL dates, so amounts that sit on a
    different day on each side (batch/timing differences) cancel out. Status uses the same rules."""
    cols = ["Location", "Normalized Flag", f"{side} Total", "CMS Total", "Variance", "Status", f"{side} Entry Count",
            "CMS Entry Count", "Dates Matched", "Dates With Differences", "First Date", "Last Date"]
    if summary.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for (loc, flag), g in summary.groupby(["Location", "Normalized Flag"], sort=True):
        left, right = round(g[f"{side} Total"].sum(), 2), round(g["CMS Total"].sum(), 2)
        has_left, has_right = (g[f"{side} Entry Count"] > 0).any(), (g["CMS Entry Count"] > 0).any()
        if has_left and not has_right:
            status = f"{side} Only"
        elif has_right and not has_left:
            status = CMS_ONLY
        else:
            status = MATCHED if abs(left - right) <= tolerance + 1e-9 else MISMATCH
        rows.append({"Location": loc, "Normalized Flag": flag, f"{side} Total": left, "CMS Total": right,
                     "Variance": round(left - right, 2), "Status": status,
                     f"{side} Entry Count": int(g[f"{side} Entry Count"].sum()),
                     "CMS Entry Count": int(g["CMS Entry Count"].sum()),
                     "Dates Matched": int((g["Status"] == MATCHED).sum()),
                     "Dates With Differences": int((g["Status"] != MATCHED).sum()),
                     "First Date": g["Value Date"].min(), "Last Date": g["Value Date"].max()})
    return pd.DataFrame(rows, columns=cols)


_FLAG_ORDER = {DEBIT: 0, CREDIT: 1}


def pivot_view(summary: pd.DataFrame, side: str = "Bank", flags: tuple[str, ...] = (CREDIT,)) -> pd.DataFrame:
    """Plain Location / Value Date / totals layout (like a pivot table) for the given flags (credits only by default):
    the location is written once per block, the date once per day (if several flags are asked for, the other flag is
    a second row for the same day), then a Grand Total row."""
    cols = ["Location", "Value Date", f"{side} Total", "CMS Total"]
    summary = summary[summary["Normalized Flag"].isin(flags)]
    if summary.empty:
        return pd.DataFrame(columns=cols)
    ordered = summary.assign(_flag=summary["Normalized Flag"].map(lambda f: _FLAG_ORDER.get(f, 2))) \
        .sort_values(["Location", "Value Date", "_flag"], kind="stable").reset_index(drop=True)
    new_loc = ordered["Location"] != ordered["Location"].shift()
    new_day = new_loc | (ordered["Value Date"] != ordered["Value Date"].shift())
    out = pd.DataFrame({cols[0]: ordered["Location"].where(new_loc, ""), cols[1]: ordered["Value Date"].where(new_day, ""),
                        cols[2]: ordered[cols[2]], cols[3]: ordered["CMS Total"]})
    total = {cols[0]: "Grand Total", cols[1]: "", cols[2]: round(out[cols[2]].sum(), 2), cols[3]: round(out[cols[3]].sum(), 2)}
    return pd.concat([out, pd.DataFrame([total])], ignore_index=True)


def run_reco(bank_raw: pd.DataFrame, cms_raw: pd.DataFrame, config: RecoConfig | None = None,
             file_issues: list[dict] | None = None) -> RecoResult:
    config = config or RecoConfig()
    bank, cms = normalize_bank(bank_raw, config), normalize_cms(cms_raw, config)
    summary = reconcile(bank, cms, config)
    diag, warnings = diagnostics(bank, cms, config, file_issues)
    return RecoResult(summary, summary[summary["Status"] != MATCHED].reset_index(drop=True), diag, bank, cms,
                      warnings, config, period=period_summary(summary, "Bank", config.tolerance))


def run_folders(bank_dir, cms_dir, config: RecoConfig | None = None) -> RecoResult:
    bank_raw, bank_issues = read_folder(bank_dir, read_bank_file)
    cms_raw, cms_issues = read_folder(cms_dir, read_cms_file)
    issues = [{**i, "file": f"[bank] {i['file']}"} for i in bank_issues] + \
             [{**i, "file": f"[cms] {i['file']}"} for i in cms_issues]
    return run_reco(bank_raw, cms_raw, config, issues)


def write_excel(result: RecoResult, path: str | Path) -> Path:
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    path = Path(path)
    sheets = {"Location_Date_Summary": result.summary,
              "Summary_View_Credits": pivot_view(result.summary, result.bank_label),
              "Exceptions_To_Review": result.exceptions}
    if result.period is not None:
        sheets["Location_Period_Summary"] = result.period
    sheets |= {"Diagnostics": result.diagnostics, f"{result.bank_label}_Normalized": result.bank, "CMS_Normalized": result.cms}
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            sheet.freeze_panes = "A2"
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="305496")
            for index, column in enumerate(frame.columns, start=1):
                longest = max([len(str(column))] + [len(str(v)) for v in frame[column].head(200)])
                sheet.column_dimensions[get_column_letter(index)].width = min(max(10, longest + 2), 60)
            sheet.auto_filter.ref = sheet.dimensions
            if name == "Summary_View_Credits":
                for row in sheet.iter_rows(min_row=2):
                    for cell in row[2:4]:
                        cell.number_format = "#,##0.00"
                    if row[0].value == "Grand Total":
                        for cell in row:
                            cell.font = Font(bold=True)
    return path
