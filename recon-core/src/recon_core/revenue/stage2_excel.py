"""Excel outputs for revenue reco stage 2 (Final EMSIS vs SAP).

- The reco workbook: Summary (bridge, controls), one sheet per parameter with both directions side by side
  ("EMSIS -> SAP" and "SAP -> EMSIS", as Finance checks them), Manual entries and By order.
- "Rev Dump Final": the SAP dump exactly as exported plus Finance's six yellow columns (Frequency,
  Freq Name, Vertical, Category, Parent IO, AA), for every line of every period in the file.
"""

from datetime import datetime
from pathlib import Path
from typing import BinaryIO

import polars as pl
import xlsxwriter

from recon_core.io.xlsx_reader import read_table
from recon_core.revenue.excel import _Book
from recon_core.revenue.final_emsis import _typed
from recon_core.revenue.stage2 import PARAM_LABEL, STATUSES, IoMap, Masters, Stage2Result, decode_pc
from recon_core.sources.revenue import SAP_REV

ITEM_COLUMNS = [
    ("Code", "code", "text"),
    ("Name", "name", "text"),
    ("EMSIS rows", "emsis_rows", "int"),
    ("EMSIS Net Amount", "emsis_paise", "money"),
    ("SAP lines", "sap_rows", "int"),
    ("SAP revenue", "sap_paise", "money"),
    ("Difference (EMSIS - SAP)", "gap_paise", "money"),
    ("Status", "status", "text"),
    ("Not in masters", "unmapped", "bool"),
]
MANUAL_COLUMNS = [
    ("DocumentNo", "document_no", "text"),
    ("Profit Ctr", "profit_center", "text"),
    ("Lines", "lines", "int"),
    ("SAP amount", "amount_paise", "money"),
    ("Revenue effect", "revenue_paise", "money"),
    ("Document Header Text", "header_text", "text"),
    ("Text", "text", "text"),
    ("User Name", "user_name", "text"),
    ("Posting date", "posting_date", "text"),
]
YELLOW = ("Frequency", "Freq Name", "Vertical", "Category", "Parent IO", "AA")


def _block(book: _Book, ws, top: int, left: int, title: str, frame: pl.DataFrame, reviews: dict, param: str) -> None:
    ws.write(top, left, title, book.bold)
    headers = [c[0] for c in ITEM_COLUMNS] + ["Review decision", "Review comment"]
    for i, h in enumerate(headers):
        ws.write(top + 1, left + i, h, book.head)
    for r, rec in enumerate(frame.iter_rows(named=True), start=top + 2):
        for i, (_, name, kind) in enumerate(ITEM_COLUMNS):
            book.value(ws, r, left + i, rec.get(name), kind)
        review = reviews.get(f"{param}:{rec['code']}", {})
        ws.write_string(r, left + len(ITEM_COLUMNS), review.get("decision") or "")
        ws.write_string(r, left + len(ITEM_COLUMNS) + 1, review.get("comment") or "")


def _param_sheet(book: _Book, param: str, frame: pl.DataFrame, reviews: dict) -> None:
    ws = book.wb.add_worksheet(PARAM_LABEL[param][:31] if param != "order" else "By order")
    width = len(ITEM_COLUMNS) + 2
    ws.set_column(0, 2 * width, 15)
    ws.set_column(1, 1, 26)
    ws.set_column(width + 2, width + 2, 26)
    emsis_side = frame.filter(pl.col("emsis_rows").is_not_null())
    sap_side = frame.filter(pl.col("sap_rows").is_not_null())
    _block(book, ws, 0, 0, f"EMSIS -> SAP ({emsis_side.height})", emsis_side, reviews, param)
    _block(book, ws, 0, width + 1, f"SAP -> EMSIS ({sap_side.height})", sap_side, reviews, param)
    ws.freeze_panes(2, 0)


def _summary(book: _Book, result: Stage2Result, run_info: dict) -> None:
    ws = book.wb.add_worksheet("Summary")
    ws.set_column(0, 0, 52)
    ws.set_column(1, 6, 18)
    ws.write(0, 0, f"Revenue reco stage 2: Final EMSIS vs SAP, month {result.month} (SAP period {result.period})",
             book.title)
    r = 2
    info = {
        "Generated": run_info.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "Run by": run_info.get("run_by", ""),
        "Run ID": str(run_info.get("run_id", "")),
        "Stage 1 run": str(run_info.get("stage1_run", "")),
        "Masters": str(run_info.get("masters", "")),
        "Rounding limit (Rs)": f"{result.tolerance_paise / 100:,.2f}",
        "EMSIS file": f"{run_info.get('emsis_file') or result.stage1.emsis.file_name}  (SHA-256 {result.stage1.emsis.sha256[:16]}...)",
        "SAP dump": f"{run_info.get('sap_file') or result.sap.file_name}  (SHA-256 {result.sap.sha256[:16]}...)",
        "Manual SAP entries": result.logic.manual_text(result.masters),
        "Parent IO": (f"child IO types ending {' / '.join(result.masters.child_io_suffixes)}"
                      f"{' or ' + ', '.join(result.masters.child_io_types) if result.masters.child_io_types else ''}"
                      f" roll up through PTOC ({run_info.get('ptoc_file') or 'no PTOC'})"
                      if result.logic.io_source == "ptoc" else "Parent IO list in the masters (earlier logic)"),
    }
    for label, value in info.items():
        ws.write(r, 0, label, book.bold)
        ws.write(r, 1, value)
        r += 1

    t = result.totals()
    r += 1
    ws.write_row(r, 0, ["Bridge", "Rows / lines", "Amount (Rs)"], book.head)
    for label, rows, amount in [
        ("EMSIS counted (Final EMSIS main sheet)", t["emsis"]["rows"], t["emsis"]["net_paise"]),
        ("Less: differences (EMSIS - SAP system postings)", None, -t["difference_paise"]),
        ("= SAP system postings (revenue, sign turned positive)", t["sap_system"]["lines"], t["sap_system"]["revenue_paise"]),
        ("Add: manual entries (Type SS)", t["sap_manual"]["lines"], t["sap_manual"]["revenue_paise"]),
        (f"= SAP revenue for {result.period}", t["sap_period"]["lines"], t["sap_period"]["revenue_paise"]),
        (f"SAP amount for {result.period} as in the dump (credit negative)", t["sap_period"]["lines"],
         t["sap_period"]["amount_paise"]),
    ]:
        r += 1
        ws.write(r, 0, label)
        if rows is not None:
            ws.write_number(r, 1, rows)
        book.value(ws, r, 2, amount, "money")

    r += 2
    ws.write_row(r, 0, ["Other periods in the SAP dump (not compared)", "Lines", "Amount (Rs)"], book.head)
    for period, s in result.other_periods.items():
        r += 1
        ws.write(r, 0, period)
        ws.write_number(r, 1, s["lines"])
        book.value(ws, r, 2, s["amount_paise"], "money")

    r += 2
    ws.write_row(r, 0, ["Parameter / status", "Items", "Difference (Rs)", "Need a decision"], book.head)
    for param, statuses in result.status_summary().items():
        r += 1
        ws.write(r, 0, PARAM_LABEL[param], book.bold)
        for status in STATUSES:
            s = statuses[status]
            r += 1
            ws.write(r, 0, f"  {status}")
            ws.write_number(r, 1, s["items"])
            book.value(ws, r, 2, s["gap_paise"], "money")
            ws.write_number(r, 3, s["needs_decision"])

    r += 2
    ws.write_row(r, 0, ["Control check", "Expected", "Actual", "Result"], book.head)
    for c in result.controls:
        r += 1
        kind = "int" if ("lines" in c.name or "rows" in c.name) else "money"
        ws.write(r, 0, c.name)
        book.value(ws, r, 1, c.expected, kind)
        book.value(ws, r, 2, c.actual, kind)
        ws.write(r, 3, "OK" if c.ok else "FAILED", book.ok if c.ok else book.bad)


def write_stage2_excel(result: Stage2Result, target: str | BinaryIO, run_info: dict | None = None,
                       reviews: dict[str, dict] | None = None) -> None:
    """`reviews` maps "param:code" -> {"decision", "comment"} from the review screen."""
    run_info, reviews = run_info or {}, reviews or {}
    book = _Book(target)
    _summary(book, result, run_info)
    for param in result.logic.params:
        _param_sheet(book, param, result.items[param], reviews)
    manual = result.manual.drop("excel_rows") if "excel_rows" in result.manual.columns else result.manual
    book.table("Manual entries", MANUAL_COLUMNS, manual)
    _param_sheet(book, "order", result.items["order"], reviews)
    invalid = result.sap_lines.filter(~pl.col("pc_ok"))
    if invalid.height:
        book.table("No profit centre", [("Sheet row", "excel_row", "int"), ("Profit Ctr", "profit_center", "text"),
                                        ("Type", "doc_type", "text"), ("DocumentNo", "document_no", "text"),
                                        ("Document Header Text", "header_text", "text"), ("Order", "order", "text"),
                                        ("SAP amount", "amount_paise", "money")], invalid)
    book.wb.close()


def write_rev_dump_final(sap_path: str | Path, masters: Masters, target: str | Path | BinaryIO,
                         io_map: IoMap | None = None) -> dict:
    """The SAP dump as exported (every column, every line) plus Finance's yellow columns. Parent IO comes from
    `io_map` (the run's child-IO rule and PTOC); without one, from the masters' Parent IO list (earlier runs)."""
    raw = read_table(sap_path, SAP_REV.required_headers).frame
    columns = [c for c in raw.columns if c != "_excel_row"]
    pc_col = SAP_REV.fields["profit_center"].column(columns)
    order_col = SAP_REV.fields["order"].column(columns)
    wb = xlsxwriter.Workbook(target, {"in_memory": True})
    head = wb.add_format({"bold": True, "bg_color": "#F1F5F9", "border": 1})
    yellow_head = wb.add_format({"bold": True, "bg_color": "#FFFF00", "border": 1})
    day = wb.add_format({"num_format": "dd.mm.yyyy"})
    ws = wb.add_worksheet("Rev Dump_Final")
    ws.write_row(0, 0, columns, head)
    ws.write_row(0, len(columns), list(YELLOW), yellow_head)
    ws.freeze_panes(1, 0)
    io_map = io_map or IoMap(masters, None)
    stats = {"rows": 0, "no_profit_centre": 0, "orders_flagged": 0}
    for i, rec in enumerate(raw.iter_rows(named=True), start=1):
        for c, name in enumerate(columns):
            value = _typed(rec.get(name))
            if value is None:
                continue
            if isinstance(value, datetime):
                ws.write_datetime(i, c, value, day)
            elif isinstance(value, int | float):
                ws.write_number(i, c, value)
            else:
                ws.write_string(i, c, value)
        decoded = decode_pc(rec.get(pc_col))
        order = _clean_id(rec.get(order_col))
        parent, flag = io_map.parent(order)
        if flag:
            stats["orders_flagged"] += 1
        if decoded is None:
            stats["no_profit_centre"] += 1
        values = [
            decoded["frequency"] if decoded else "",
            masters.frequencies.get(decoded["frequency"], "") if decoded else "",
            decoded["vertical"] if decoded else "",
            masters.verticals.get(decoded["vertical"], "") if decoded else "",
            parent,
            order[:4],
        ]
        for k, v in enumerate(values):
            if not v:
                continue
            if YELLOW[k] in ("Vertical", "Parent IO") and v.isdigit():  # numbers in Finance's sheet (6, not "06")
                ws.write_number(i, len(columns) + k, int(v))
            else:
                ws.write_string(i, len(columns) + k, v)
        stats["rows"] += 1
    ws.autofilter(0, 0, max(stats["rows"], 1), len(columns) + len(YELLOW) - 1)
    wb.close()
    return stats


def _clean_id(value) -> str:
    text = (str(value) if value is not None else "").strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text

