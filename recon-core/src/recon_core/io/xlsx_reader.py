"""Read spreadsheet exports (.xlsb, .xlsx, .xls, .csv) with every cell kept as text.

Keeping text avoids the classic Excel damage (lost leading zeros, 15-digit limit);
the normalize module converts the columns we actually use.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import fastexcel
import polars as pl

HEADER_SCAN_ROWS = 30
EXCEL_SUFFIXES = {".xlsb", ".xlsx", ".xlsm", ".xls"}
EXCEL_ROW = "_excel_row"  # added column: 1-based row number in the source sheet


class ReadProblem(ValueError):
    """The file cannot be used; the message is shown to the user as is."""


@dataclass(frozen=True)
class RawTable:
    file_name: str
    sha256: str
    sheet: str
    header_row: int  # 0-based row index of the header in the sheet
    frame: pl.DataFrame  # every source column is text, plus EXCEL_ROW


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# A required header is one name, or a tuple of names any one of which will do (e.g. the June SAP dump
# says " Amt in loc.cur." and the July dump "Local Crcy Amt"). Header cells are compared stripped.
Required = str | tuple[str, ...]


def _names(requirement: Required) -> tuple[str, ...]:
    return tuple(n.strip() for n in ((requirement,) if isinstance(requirement, str) else requirement))


def _satisfied(requirement: Required, cells: set[str]) -> bool:
    return any(n in cells for n in _names(requirement))


def _find_header_row(rows: list[list[str | None]], required: list[Required]) -> int | None:
    for index, row in enumerate(rows):
        cells = {str(c).strip() for c in row if c is not None}
        if all(_satisfied(r, cells) for r in required):
            return index
    return None


def _read_excel(path: Path, required: list[Required]) -> tuple[str, int, pl.DataFrame]:
    try:
        reader = fastexcel.read_excel(str(path))
    except Exception as exc:  # fastexcel raises its own error types
        raise ReadProblem(f"{path.name}: cannot open as a spreadsheet ({exc})") from exc

    closest: tuple[int, str] | None = None
    for sheet in reader.sheet_names:
        preview = reader.load_sheet(
            sheet, header_row=None, n_rows=HEADER_SCAN_ROWS, dtypes="string"
        ).to_polars()
        rows = [list(r) for r in preview.iter_rows()]
        header_row = _find_header_row(rows, required)
        if header_row is not None:
            frame = reader.load_sheet(sheet, header_row=header_row, dtypes="string").to_polars()
            return sheet, header_row, frame
        best = max((sum(_satisfied(q, {str(c).strip() for c in r if c}) for q in required) for r in rows), default=0)
        if closest is None or best > closest[0]:
            closest = (best, sheet)

    raise ReadProblem(_missing_message(path.name, required, reader, closest))


def _missing_message(name, required, reader, closest) -> str:
    sheet = closest[1] if closest else reader.sheet_names[0]
    preview = reader.load_sheet(sheet, header_row=None, n_rows=HEADER_SCAN_ROWS, dtypes="string")
    seen = {str(c).strip() for r in preview.to_polars().iter_rows() for c in r if c}
    missing = [" or ".join(_names(c)) for c in required if not _satisfied(c, seen)]
    return f"{name}: required columns not found: {', '.join(missing)}"


def _stripped_headers(frame: pl.DataFrame) -> pl.DataFrame:
    """' Amt in loc.cur.' -> 'Amt in loc.cur.', unless that would clash with another column."""
    names = frame.columns
    renames = {}
    for name in names:
        clean = name.strip()
        if clean != name and clean not in names and clean not in renames.values():
            renames[name] = clean
    return frame.rename(renames) if renames else frame


def _read_csv(path: Path, required: list[Required]) -> tuple[str, int, pl.DataFrame]:
    frame = pl.read_csv(path, infer_schema=False, encoding="utf8-lossy")
    seen = {c.strip() for c in frame.columns}
    missing = [" or ".join(_names(c)) for c in required if not _satisfied(c, seen)]
    if missing:
        raise ReadProblem(f"{path.name}: required columns not found: {', '.join(missing)}")
    return "csv", 0, frame


def read_table(path: str | Path, required: list[Required]) -> RawTable:
    """Read the first sheet that contains all `required` headers (each a name or a tuple of alternatives).
    Column names come back stripped of surrounding spaces."""
    path = Path(path)
    if not path.exists():
        raise ReadProblem(f"{path.name}: file not found")
    suffix = path.suffix.lower()
    if suffix in EXCEL_SUFFIXES:
        sheet, header_row, frame = _read_excel(path, required)
    elif suffix == ".csv":
        sheet, header_row, frame = _read_csv(path, required)
    else:
        raise ReadProblem(f"{path.name}: unsupported file type {suffix or '(none)'}")

    frame = _stripped_headers(frame)
    # Remember each row's spreadsheet row number, then drop fully empty rows some exports carry.
    data_columns = frame.columns
    frame = frame.with_row_index(EXCEL_ROW).with_columns(
        (pl.col(EXCEL_ROW).cast(pl.Int64) + header_row + 2).alias(EXCEL_ROW)
    )
    frame = frame.filter(~pl.all_horizontal(pl.col(data_columns).is_null()))
    return RawTable(
        file_name=path.name,
        sha256=file_sha256(path),
        sheet=sheet,
        header_row=header_row,
        frame=frame,
    )


# ---------- whole-sheet grids (bank statements: header row and layout are not known in advance) ----------

Cell = str | None


@dataclass(frozen=True)
class GridSheet:
    name: str
    rows: list[list[Cell]]  # rows[i] is spreadsheet row i + 1; cells are trimmed text or None


@dataclass(frozen=True)
class RawGrid:
    file_name: str
    sha256: str
    sheets: list[GridSheet]


def _cell(value) -> Cell:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


class _HtmlTable(HTMLParser):
    """Rows of every <table> in an HTML page (many bank '.xls' downloads are really HTML)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[Cell]] = []
        self._row: list[Cell] | None = None
        self._cell: list[str] | None = None
        self._span = 1

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            span = dict(attrs).get("colspan") or "1"
            self._span = int(span) if span.isdigit() else 1
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(_cell(re.sub(r"\s+", " ", "".join(self._cell))))  # HTML spacing is layout only
            self._row.extend([None] * (self._span - 1))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _delimited_rows(text: str) -> list[list[Cell]]:
    sample = text[:16384]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text), dialect)]


def _excel_sheets(path: Path) -> list[GridSheet]:
    try:
        reader = fastexcel.read_excel(str(path))
    except Exception as exc:  # fastexcel raises its own error types
        raise ReadProblem(f"{path.name}: cannot open as a spreadsheet ({exc})") from exc
    sheets = []
    for name in reader.sheet_names:
        frame = reader.load_sheet(name, header_row=None, dtypes="string").to_polars()
        sheets.append(GridSheet(name, [[_cell(c) for c in row] for row in frame.iter_rows()]))
    return sheets


def read_grid(path: str | Path) -> RawGrid:
    """Every sheet as rows of text cells, header not assumed. The file type is decided by its content,
    not its name: real Excel (zip or OLE), an HTML table saved as .xls, or delimited text (, ; tab |)."""
    path = Path(path)
    if not path.exists():
        raise ReadProblem(f"{path.name}: file not found")
    raw = path.read_bytes()
    head = raw[:4096].lstrip().lower()
    if raw[:4] == b"PK\x03\x04" or raw[:4] == b"\xd0\xcf\x11\xe0":
        sheets = _excel_sheets(path)
    elif b"<table" in head or b"<html" in head or b"<!doctype html" in head:
        parser = _HtmlTable()
        parser.feed(_decode(raw))
        sheets = [GridSheet("html", parser.rows)]
    elif path.suffix.lower() in EXCEL_SUFFIXES | {".csv", ".txt"}:
        sheets = [GridSheet("text", _delimited_rows(_decode(raw)))]
    else:
        raise ReadProblem(f"{path.name}: unsupported file type {path.suffix.lower() or '(none)'}")
    if not any(any(c for c in row) for sheet in sheets for row in sheet.rows):
        raise ReadProblem(f"{path.name}: the file is empty")
    return RawGrid(path.name, file_sha256(path), sheets)
