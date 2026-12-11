"""Finance's manual entry trackers (stage 3): the "Revenue adjustment entry Format" each team keeps.

Every tracker uses the same template, but the sheet that holds it is named differently in each file
("Format", "DATA", "Main DATA", "May"), and the files also carry their owners' own SAP extracts and
pivots. The reader takes the first sheet that has the template's key columns, whatever it is called.

A tracker lists whole journal entries: the revenue leg (GL code starting with 5) and the balance-sheet leg
(GL 2... / 3..., e.g. 24000601 deferred revenue). Only revenue lines are compared with SAP (Finance's rule).
Amount signs are not consistent between trackers, so the amount is kept as typed and SAP's sign is used later.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from recon_core.io.xlsx_reader import EXCEL_ROW, read_table
from recon_core.normalize import ValueProblem, clean_text, to_hundredths
from recon_core.sources.base import Problem

LABEL = "Manual entry tracker"
REVENUE_GL_PREFIX = "5"

# Logical field -> (template header, other names seen in the files)
KEY_FIELDS = {
    "document_no": ("Document No", ("Document No.", "Doc No", "Document Number")),
    "profit_center": ("Profit Center (A Basis)", ("Profit Center", "Profit Centre (A Basis)")),
    "gl_code": ("GL Code", ("GL Account", "G/L Account")),
    "amount": ("Amount", ()),
}
DETAIL_FIELDS = {
    "region": "Region", "month": "Month", "agr_id": "Agr ID", "release_order": "Release Order",
    "internal_order": "Internal Order (IO)", "io_desc": "Internal Order Description", "brand": "Brand Name",
    "agency": "Agency", "client": "Client", "a_basis": "A Basis", "b_basis": "B Basis",
    "gl_desc": "GL Description", "entry_type": "Prebilling/Consumption", "remark": "Remark (if any)",
    "ro_category": "RO Category Name", "deal_type": "Deal type Name", "comm_type": "Comm Type Name",
    "seconds": "Seconds", "sales_person": "Sales person", "pernr": "PERNR", "agency_no": "Agency No",
    "adv_id": "Adv Id", "playing_channel_id": "Channel ID-Playing", "source_channel_id": "Sourcing Channel ID",
    "commercial_type_id": "Commercial type ID", "rj_name": "RJ Name",
}
# Finance's template, in its order: header -> logical field ("Sr. No." is renumbered when trackers are merged)
TEMPLATE_COLUMNS = (
    ("Sr. No.", None), ("Region", "region"), ("Month", "month"), ("Agr ID", "agr_id"),
    ("Release Order", "release_order"), ("Internal Order (IO)", "internal_order"),
    ("Internal Order Description", "io_desc"), ("Brand Name", "brand"), ("Agency", "agency"), ("Client", "client"),
    ("Profit Center (A Basis)", "profit_center"), ("A Basis", "a_basis"), ("B Basis", "b_basis"),
    ("GL Code", "gl_code"), ("GL Description", "gl_desc"), ("Document No", "document_no"),
    ("Prebilling/Consumption", "entry_type"), ("Amount", "amount_paise"), ("Remark (if any)", "remark"),
    ("RO Category Name", "ro_category"), ("Deal type Name", "deal_type"), ("Comm Type Name", "comm_type"),
    ("Seconds", "seconds"), ("Sales person", "sales_person"), ("PERNR", "pernr"), ("Agency No", "agency_no"),
    ("Adv Id", "adv_id"), ("Channel ID-Playing", "playing_channel_id"), ("Sourcing Channel ID", "source_channel_id"),
    ("Commercial type ID", "commercial_type_id"),
)
_ID = re.compile(r"^\d+(\.0+)?$")


def clean_id(value) -> str:
    """"9920001952" / "9920001952.0" -> "9920001952"; anything else stays as typed (trimmed)."""
    text = (str(value) if value is not None else "").strip()
    return text.split(".")[0] if _ID.match(text) else text


@dataclass
class TrackerData:
    file_name: str
    sha256: str
    sheet: str
    lines: pl.DataFrame  # every entry line: source columns + logical fields + is_revenue / problem flags
    problems: list[Problem] = field(default_factory=list)
    skipped: int = 0  # blank rows and repeated header rows

    @property
    def revenue(self) -> pl.DataFrame:
        return self.lines.filter(pl.col("is_revenue"))

    def summary(self) -> dict:
        revenue = self.revenue
        return {"rows": self.lines.height, "month": None, "net_paise": int(revenue["amount_paise"].sum()),
                "duration_x100": 0, "sheet": self.sheet, "revenue_lines": revenue.height,
                "other_lines": self.lines.height - revenue.height, "skipped": self.skipped,
                "revenue_paise": int(revenue["amount_paise"].sum())}


def _column(columns: list[str], header: str, aliases: tuple[str, ...] = ()) -> str | None:
    lowered = {c.strip().lower(): c for c in columns}
    for name in (header, *aliases):
        if name.strip().lower() in lowered:
            return lowered[name.strip().lower()]
    return None


def load_tracker(path: str | Path) -> TrackerData:
    """Read one tracker. Raises ReadProblem when no sheet has the template's key columns."""
    raw = read_table(path, [(h, *a) for h, a in KEY_FIELDS.values()])
    frame = raw.frame
    columns = {name: _column(frame.columns, h, a) for name, (h, a) in KEY_FIELDS.items()}
    details = {name: _column(frame.columns, h) for name, h in DETAIL_FIELDS.items()}

    records, problems, skipped = [], [], 0
    bad_amounts: list[str] = []
    for rec in frame.iter_rows(named=True):
        doc = clean_id(rec.get(columns["document_no"]))
        pc = (rec.get(columns["profit_center"]) or "").strip().upper()
        gl = clean_id(rec.get(columns["gl_code"]))
        amount_text = rec.get(columns["amount"])
        # Repeated header rows (Finance's files paste the header again) and empty lines are not entries.
        if doc.lower() == KEY_FIELDS["document_no"][0].lower() or gl.lower() == KEY_FIELDS["gl_code"][0].lower():
            skipped += 1
            continue
        if not doc and not pc and not gl and (amount_text is None or str(amount_text).strip() == ""):
            skipped += 1
            continue
        try:
            amount = to_hundredths(amount_text)
        except ValueProblem:
            amount = 0
            bad_amounts.append(f"row {rec[EXCEL_ROW]}: {amount_text!r}")
        line = {
            "excel_row": rec[EXCEL_ROW], "document_no": doc, "profit_center": pc, "gl_code": gl,
            "amount_paise": amount, "is_revenue": gl.startswith(REVENUE_GL_PREFIX),
            "missing": ", ".join(n for n, v in (("Document No", doc), ("Profit Center", pc), ("GL Code", gl)) if not v),
        }
        for name, col in details.items():
            value = rec.get(col) if col else None
            line[name] = clean_id(value) if name in ("release_order", "agr_id", "internal_order", "pernr", "agency_no",
                                                     "adv_id", "playing_channel_id", "source_channel_id",
                                                     "commercial_type_id") else clean_text(value)
        records.append(line)

    schema = {"excel_row": pl.Int64, "document_no": pl.String, "profit_center": pl.String, "gl_code": pl.String,
              "amount_paise": pl.Int64, "is_revenue": pl.Boolean, "missing": pl.String,
              **{name: pl.String for name in DETAIL_FIELDS}}
    lines = pl.DataFrame(records, schema=schema, orient="row") if records else pl.DataFrame(schema=schema)
    name = raw.file_name
    if bad_amounts:
        problems.append(Problem("error", f"{name}: {len(bad_amounts)} unreadable amounts: {'; '.join(bad_amounts[:5])}"))
    incomplete = lines.filter(pl.col("is_revenue") & (pl.col("missing") != ""))
    if incomplete.height:
        problems.append(Problem("warning", f"{name}: {incomplete.height} revenue lines without "
                                           f"{', '.join(sorted(set(', '.join(incomplete['missing']).split(', '))))} "
                                           f"(rows {', '.join(map(str, incomplete['excel_row'].head(5).to_list()))})"))
    if not lines.filter(pl.col("is_revenue")).height:
        problems.append(Problem("warning", f"{name}: no revenue lines (GL code starting with 5)"))
    return TrackerData(file_name=name, sha256=raw.sha256, sheet=raw.sheet, lines=lines, problems=problems,
                       skipped=skipped)
