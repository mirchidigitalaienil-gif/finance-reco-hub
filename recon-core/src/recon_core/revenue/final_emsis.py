"""The "Final EMSIS" file: Finance's worked ZEMSIS119 layout, columns A to BP.

Same 68 columns, order and tabs as Finance's June working file (ZEMSIS119 report for Jun 2026):
the rows that are reconciled on the main sheet, the excluded rows on Finance's tabs (Gaana, BHD_QAR,
NJ, Excluded, GL not considered), and a Notes sheet that explains the figures. Built from the stored
EMSIS export and the run's result, so it always agrees with what the Hub reconciled.
"""

import re
from datetime import date, datetime
from pathlib import Path
from typing import BinaryIO

import polars as pl
import xlsxwriter

from recon_core.io.xlsx_reader import read_table
from recon_core.normalize import rupees
from recon_core.revenue.stage1 import Stage1Result
from recon_core.sources.revenue import EMSIS

# (output header, where the value comes from). A plain string is the export column of that name;
# "_1" picks the second column of a repeated name in the export. Derived values start with "=".
FINAL_EMSIS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Sl.No.", "=serial"), ("Fi Year", "=blank"), ("FY", "=fy"), ("Year Month", "Year Month"),  # Fi Year: blank in Finance's file
    ("Month", "=month"), ("Quarter", "=quarter"), ("Telecast Date", "=blank"), ("Airing Date", "Airing Date"),
    ("Release order", "Release order"), ("RO Name", "RO Name"), ("RO Date", "RO Date"), ("Agr Id", "Agr Id"),
    ("Agre Name", "Agre Name"), ("Agency ID", "Agency ID"), ("Agency Name", "Agency Name"),
    ("Advertiser SAP Code", "Advertiser SAP Code"), ("Adv ID", "Adv ID"), ("Adv Name", "Adv Name"),
    ("Deal type Group", "Deal type Group"), ("Segment", "=blank"), ("Deal type Id", "Deal type Id"),
    ("Deal type Name", "Deal type Name"), ("Commercial type ID", "Commercial type ID"),
    ("Comm Type Name", "Comm Type Name"), ("Brand Name", "Brand Name"), ("Brand Category", "Brand Category"),
    ("Brand Group Category", "Brand Group Category"), ("Advertiser Category ID", "Advertiser Category ID"),
    ("Advertiser Category", "Advertiser Category"), ("RO Category ID", "RO Category ID"),
    ("RO Category Name", "RO Category Name"), ("Final Category", "=blank"), ("Team Cat Name", "Team Cat Name"),
    ("Sales Team Name", "Sales Team Name"), ("Sales person", "Sales person_1"), ("Sales Category", "Sales Category"),
    ("Time Zone", "Time Zone"), ("GL Account", "GL Account"), ("GL Description", "GL Description"),
    ("Control Field 1", "Control Field 1"), ("Internal Order", "Internal Order"),
    ("Internal order Desc", "Internal order Desc"), ("Invoice Type", "Invoice Type"), ("Header Text", "Header Text"),
    ("Special Discount", "Special Discount"), ("Special Discount Amount", "Special Discount Amount"),
    ("Slab ID", "Slab ID"), ("Currency", "Currency"), ("Xcurrency Rate", "Xcurrency Rate"),
    ("Res Channel ID", "Res Channel ID"), ("Source Channel ID", "Source Channel ID"),
    ("B-Basis", "Source Channel"),  # Finance's B-Basis is the sourcing station
    ("Classification-B", "=blank"), ("Profit Center", "Profit Center"), ("Frequency Code", "=blank"),
    ("A-Basis", "=blank"), ("Playing Channel ID", "Playing Channel ID"), ("A Sl.No.", "=blank"),
    ("Classification - A", "=blank"), ("Top 8/27 Stations", "=blank"), ("Vertical Code", "=blank"),
    ("UOM", "UOM"), ("Rate/UOM ID", "Rate/UOM ID"), ("Rate/UOM", "Rate/UOM"), ("Duration", "Duration"),
    ("Seconds", "=seconds"), ("Gross Amount", "Gross Amount"), ("Net Amount", "=net"),
)
assert len(FINAL_EMSIS_COLUMNS) == 68  # A..BP

# Excluded rows go to Finance's tabs; a rule not listed here gets a tab of its own name.
TAB_FOR_RULE = {
    "Gaana": "Gaana", "In-House": "Gaana", "Brand licensing": "Excluded",
    "Deferred revenue": "GL not considered", "Doha & Bahrain": "BHD_QAR", "New Jersey": "NJ",
}
TAB_ORDER = ("GL not considered", "Excluded", "Gaana", "BHD_QAR", "NJ")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?: 00:00:00)?$")
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?$")


def fiscal_year(yyyymm: str) -> str:
    """Indian fiscal year label: April 2026 to March 2027 is "FY27"."""
    year, month = int(yyyymm[:4]), int(yyyymm[4:6])
    return f"FY{(year + 1 if month >= 4 else year) % 100:02d}"


def quarter(yyyymm: str) -> str:
    """Apr-Jun = Q1 ... Jan-Mar = Q4, e.g. "Q1 FY27"."""
    month = int(yyyymm[4:6])
    return f"Q{(month - 4) % 12 // 3 + 1} {fiscal_year(yyyymm)}"


def main_sheet_name(yyyymm: str) -> str:
    return f"Final ZEMSIS119 report for {MONTHS[int(yyyymm[4:6]) - 1]} {yyyymm[:4]}"[:31]


def _typed(value):
    """Export cells arrive as text; write numbers as numbers and dates as dates, like Finance's file."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    m = _DATE.match(text)
    if m:
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:  # e.g. "0000-00-00" from EMSIS: keep it as it was exported
            return text
    if _NUMBER.match(text):
        number = float(text)
        return int(number) if number.is_integer() and "." not in text and "e" not in text.lower() else number
    return text


def column_value(source: str, r: dict, month: str, serial: int):
    """The value of one Final EMSIS column for an export row `r` (joined with the run's row), as written."""
    if source == "=serial":
        return serial
    if source == "=fy":
        return fiscal_year(month)
    if source == "=month":
        return datetime(int(month[:4]), int(month[4:6]), 1)
    if source == "=quarter":
        return quarter(month)
    if source == "=blank":
        return None
    if source == "=seconds":
        return None if r["duration_not_counted"] else _typed(r.get("Duration"))
    if source == "=net":
        return r["net_paise"] / 100
    return _typed(r.get(source))


def rows_by_tab(result: Stage1Result, emsis_path: str | Path) -> tuple[dict[str, list[dict]], list[str]]:
    """The EMSIS export's rows joined with the run's result, grouped by Finance's tabs (main sheet first),
    in the export's order. Each row keeps every export column plus the run's fields (net_paise, bp_filled, ...)."""
    raw = read_table(emsis_path, EMSIS.required_headers).frame
    calc = result.rows["emsis"].select(
        pl.col("excel_row"), "excluded_rule", "missing_id", "bp_filled", "duration_not_counted", "net_paise",
        "duration_x100", "net_file_paise",
    )
    rows = raw.rename({"_excel_row": "excel_row"}).join(calc, on="excel_row", how="left").sort("excel_row")
    if rows.height != result.rows["emsis"].height:
        raise ValueError("The stored EMSIS file does not match the run")
    month = result.month

    tabs: dict[str, list[dict]] = {}
    for r in rows.iter_rows(named=True):
        if r["excluded_rule"] is not None:
            tab = TAB_FOR_RULE.get(r["excluded_rule"], r["excluded_rule"][:31])
        elif r["missing_id"]:
            tab = "Missing ID"
        else:
            tab = main_sheet_name(month)
        tabs.setdefault(tab, []).append(r)
    order = [main_sheet_name(month)] + [t for t in TAB_ORDER if t in tabs]
    order += [t for t in tabs if t not in order and t != "Missing ID"] + (["Missing ID"] if "Missing ID" in tabs else [])
    return tabs, order


def write_final_emsis(result: Stage1Result, emsis_path: str | Path, target: str | Path | BinaryIO,
                      run_info: dict | None = None) -> dict:
    """Write the Final EMSIS workbook; returns per-tab counts and amounts for the audit log."""
    tabs, order = rows_by_tab(result, emsis_path)
    month = result.month
    book = xlsxwriter.Workbook(target, {"in_memory": True})
    head = book.add_format({"bold": True, "bg_color": "#F1F5F9", "border": 1})
    day = book.add_format({"num_format": "dd-mm-yyyy"})
    filled = book.add_format({"bg_color": "#FEF3C7"})
    stats: dict = {"tabs": {}, "brand_placement": {"rows": 0, "net_paise": 0}}

    for tab in order:
        ws = book.add_worksheet(tab)
        ws.write_row(0, 0, [h for h, _ in FINAL_EMSIS_COLUMNS], head)
        ws.freeze_panes(1, 0)
        net_total = 0
        for i, r in enumerate(tabs.get(tab, []), start=1):
            for c, (header, source) in enumerate(FINAL_EMSIS_COLUMNS):
                value = column_value(source, r, month, i)
                if source == "=net" and r["bp_filled"]:
                    ws.write_number(i, c, value, filled)
                    ws.write_comment(i, c, "From ER Net Amount (Brand Placement, Net Amount was 0)")
                    continue
                if value is None:
                    continue
                if isinstance(value, datetime):
                    ws.write_datetime(i, c, value, day)
                elif isinstance(value, int | float):
                    ws.write_number(i, c, value)
                else:
                    ws.write_string(i, c, value)
            net_total += r["net_paise"]
            if r["bp_filled"]:
                stats["brand_placement"]["rows"] += 1
                stats["brand_placement"]["net_paise"] += r["net_paise"] - r["net_file_paise"]
        stats["tabs"][tab] = {"rows": len(tabs.get(tab, [])), "net_paise": int(net_total)}
        ws.autofilter(0, 0, max(len(tabs.get(tab, [])), 1), len(FINAL_EMSIS_COLUMNS) - 1)

    _notes(book, head, result, stats, run_info or {})
    book.close()
    return stats


def _notes(book, head, result: Stage1Result, stats: dict, run_info: dict) -> None:
    ws = book.add_worksheet("Notes")
    ws.set_column(0, 0, 46)
    ws.set_column(1, 2, 22)
    money = book.add_format({"num_format": "#,##0.00"})
    row = 0

    def line(label, value=None, amount=None):
        nonlocal row
        ws.write(row, 0, label)
        if value is not None:
            ws.write(row, 1, value)
        if amount is not None:
            ws.write_number(row, 2, amount / 100, money)
        row += 1

    ws.write_row(row, 0, ["Final EMSIS (columns A to BP)", "Rows", "Net Amount (Rs)"], head)
    row += 1
    for tab, s in stats["tabs"].items():
        line(tab, s["rows"], s["net_paise"])
    row += 1
    bp = stats["brand_placement"]
    line("Brand Placement rows filled from ER Net Amount (highlighted)", bp["rows"], bp["net_paise"])
    adj = result.side_totals("emsis")["adjustments"]["duration_not_counted"]
    line("Rows whose duration is not counted (CPM / CPV): Seconds left blank", adj["rows"])
    row += 1
    line("Only rows from the EMSIS export are included. A worked sheet with rows typed in by hand can")
    line("total more than this file; such rows are not part of the EMSIS data.")
    row += 1
    line("EMSIS file", result.emsis.file_name)
    line("SHA-256", result.emsis.sha256)
    for key, value in run_info.items():
        line(str(key).replace("_", " ").capitalize(), str(value))
    line("Reconciled amount (Rs)", rupees(result.side_totals("emsis")["included"]["net_paise"]))
    line("Written", date.today().isoformat())
