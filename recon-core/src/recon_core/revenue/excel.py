"""Excel workbook for revenue reco stage 1, laid out like Finance's manual Reco sheet."""

from datetime import datetime
from typing import BinaryIO

import polars as pl
import xlsxwriter

from recon_core.revenue.stage1 import (
    AMOUNT_DIFF,
    DURATION_DIFF,
    MATCHED,
    ONLY_EMSIS,
    ONLY_OBR,
    ROUNDING,
    SIDES,
    Stage1Result,
)

SIDE_LABEL = {"obr": "OBR", "emsis": "EMSIS"}

# Reco sheet lists what needs attention first.
REVIEW_ORDER = {
    s: i for i, s in enumerate([AMOUNT_DIFF, DURATION_DIFF, ONLY_OBR, ONLY_EMSIS, ROUNDING, MATCHED])
}

RECO_COLUMNS = [
    ("Key (RO&AgrID)", "key", "text"),
    ("OBR Net Amount", "obr_paise", "money"),
    ("OBR Duration", "obr_duration_x100", "num"),
    ("EMSIS Net Amount", "emsis_paise", "money"),
    ("EMSIS Duration", "emsis_duration_x100", "num"),
    ("Diff in Amt (OBR - EMSIS)", "gap_paise", "money"),
    ("Diff in Duration", "gap_duration_x100", "num"),
    ("Status", "status", "text"),
    ("Zero value", "zero_value", "bool"),
]

ROW_COLUMNS = [
    ("Source", "source", "text"),
    ("Sheet row", "excel_row", "int"),
    ("Key (RO&AgrID)", "key", "text"),
    ("Release Order", "ro", "int"),
    ("Agr ID", "agr", "int"),
    ("Deal type Group", "deal_group", "text"),
    ("Deal type Name", "deal_type", "text"),
    ("GL Account", "gl_account", "text"),
    ("GL Description", "gl_desc", "text"),
    ("Channel ID", "channel_id", "text"),
    ("Channel", "channel_name", "text"),
    ("Agency", "agency", "text"),
    ("Advertiser", "advertiser", "text"),
    ("Currency", "currency", "text"),
    ("Invoice type", "invoice_type", "text"),
    ("Net Amount", "net_paise", "money"),
    ("Duration", "duration_x100", "num"),
]


class _Book:
    def __init__(self, target):
        self.wb = xlsxwriter.Workbook(target, {"in_memory": True})
        self.title = self.wb.add_format({"bold": True, "font_size": 14})
        self.bold = self.wb.add_format({"bold": True})
        self.head = self.wb.add_format({"bold": True, "bg_color": "#FFE699", "border": 1, "text_wrap": True})
        self.money = self.wb.add_format({"num_format": "#,##0.00"})
        self.num = self.wb.add_format({"num_format": "#,##0.##"})
        self.ok = self.wb.add_format({"font_color": "#006100", "bg_color": "#C6EFCE"})
        self.bad = self.wb.add_format({"font_color": "#9C0006", "bg_color": "#FFC7CE"})

    def value(self, ws, row, col, value, kind):
        if value is None:
            ws.write_blank(row, col, None)
        elif kind == "money":
            ws.write_number(row, col, value / 100, self.money)
        elif kind == "num":
            ws.write_number(row, col, value / 100, self.num)
        elif kind == "int":
            ws.write_number(row, col, value)
        elif kind == "bool":
            ws.write_string(row, col, "Yes" if value else "")
        else:
            ws.write_string(row, col, str(value))

    def table(self, name: str, columns, frame: pl.DataFrame, extra=None):
        ws = self.wb.add_worksheet(name)
        headers = [c[0] for c in columns] + [h for h, _ in (extra or [])]
        for col, header in enumerate(headers):
            ws.write(0, col, header, self.head)
        for r, record in enumerate(frame.iter_rows(named=True), start=1):
            for col, (_, field, kind) in enumerate(columns):
                self.value(ws, r, col, record.get(field), kind)
            for offset, (_, getter) in enumerate(extra or []):
                ws.write_string(r, len(columns) + offset, getter(record) or "")
        ws.freeze_panes(1, 1)
        ws.autofilter(0, 0, max(frame.height, 1), len(headers) - 1)
        ws.set_column(0, len(headers) - 1, 16)
        return ws


def _row_frame(result: Stage1Result, which: str) -> pl.DataFrame:
    parts = []
    for side in SIDES:
        rows = result.rows[side]
        if which == "excluded":
            picked = rows.filter(pl.col("excluded_rule").is_not_null())
        else:
            picked = rows.filter(pl.col("excluded_rule").is_null() & pl.col("missing_id"))
        parts.append(picked.with_columns(pl.lit(SIDE_LABEL[side]).alias("source")))
    return pl.concat(parts, how="diagonal_relaxed")


def _summary(book: _Book, result: Stage1Result, run_info: dict):
    ws = book.wb.add_worksheet("Summary")
    ws.set_column(0, 0, 46)
    ws.set_column(1, 6, 18)
    ws.write(0, 0, f"Revenue reco stage 1: OBR vs EMSIS, month {result.month}", book.title)

    r = 2
    info = {
        "Generated": run_info.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "Run by": run_info.get("run_by", ""),
        "Run ID": str(run_info.get("run_id", "")),
        "Rule set": str(run_info.get("rule_set", "default")),
        "Rounding limit (Rs)": f"{result.tolerance_paise / 100:,.2f}",
        "OBR file": f"{result.obr.file_name}  (SHA-256 {result.obr.sha256[:16]}...)",
        "EMSIS file": f"{result.emsis.file_name}  (SHA-256 {result.emsis.sha256[:16]}...)",
    }
    for label, value in info.items():
        ws.write(r, 0, label, book.bold)
        ws.write(r, 1, value)
        r += 1

    r += 1
    ws.write_row(r, 0, ["Totals", "OBR rows", "OBR Net Amount", "EMSIS rows", "EMSIS Net Amount", "Gap (OBR - EMSIS)"], book.head)
    totals = {s: result.side_totals(s) for s in SIDES}
    for label, part in [("File total", "file"), ("Excluded by rules", "excluded"),
                        ("Missing ID (no RO, no Agr ID)", "missing_id"), ("Counted in reco", "included")]:
        r += 1
        o, e = totals["obr"][part], totals["emsis"][part]
        ws.write(r, 0, label)
        ws.write_number(r, 1, o["rows"])
        book.value(ws, r, 2, o["net_paise"], "money")
        ws.write_number(r, 3, e["rows"])
        book.value(ws, r, 4, e["net_paise"], "money")
        book.value(ws, r, 5, o["net_paise"] - e["net_paise"], "money")

    r += 2
    ws.write_row(r, 0, ["Excluded by rule", "OBR rows", "OBR Net Amount", "EMSIS rows", "EMSIS Net Amount"], book.head)
    for rule in result.rules:
        r += 1
        o = totals["obr"]["excluded_by_rule"].get(rule.name, {"rows": 0, "net_paise": 0})
        e = totals["emsis"]["excluded_by_rule"].get(rule.name, {"rows": 0, "net_paise": 0})
        ws.write(r, 0, rule.name if rule.enabled else f"{rule.name} (disabled)")
        ws.write_number(r, 1, o["rows"])
        book.value(ws, r, 2, o["net_paise"], "money")
        ws.write_number(r, 3, e["rows"])
        book.value(ws, r, 4, e["net_paise"], "money")

    r += 2
    ws.write_row(r, 0, ["Status", "Keys", "OBR Net Amount", "EMSIS Net Amount", "Gap"], book.head)
    for status, s in result.status_summary().items():
        r += 1
        ws.write(r, 0, status)
        ws.write_number(r, 1, s["keys"])
        book.value(ws, r, 2, s["obr_paise"], "money")
        book.value(ws, r, 3, s["emsis_paise"], "money")
        book.value(ws, r, 4, s["gap_paise"], "money")

    r += 2
    ws.write_row(r, 0, ["Control check", "Expected", "Actual", "Result"], book.head)
    for c in result.controls:
        r += 1
        kind = "num" if "duration" in c.name else ("int" if "rows" in c.name else "money")
        ws.write(r, 0, c.name)
        book.value(ws, r, 1, c.expected, kind)
        book.value(ws, r, 2, c.actual, kind)
        ws.write(r, 3, "OK" if c.ok else "FAILED", book.ok if c.ok else book.bad)


def write_stage1_excel(
    result: Stage1Result,
    target: str | BinaryIO,
    run_info: dict | None = None,
    reviews: dict[str, dict] | None = None,
) -> None:
    """Write the workbook to a path or binary buffer.

    `reviews` maps key -> {"decision": ..., "comment": ..., "by": ...} from the review screen.
    """
    run_info = run_info or {}
    reviews = reviews or {}
    book = _Book(target)
    _summary(book, result, run_info)

    review_cols = [
        ("Review decision", lambda rec: reviews.get(rec["key"], {}).get("decision")),
        ("Review comment", lambda rec: reviews.get(rec["key"], {}).get("comment")),
    ]
    keys = result.keys
    exceptions_first = keys.with_columns(
        pl.col("status").replace_strict(REVIEW_ORDER, return_dtype=pl.Int32).alias("_order")
    ).sort("_order", "ro", "agr").drop("_order")
    book.table("Reco", RECO_COLUMNS, exceptions_first, review_cols)
    book.table("Only in OBR", RECO_COLUMNS, keys.filter(pl.col("status") == ONLY_OBR), review_cols)
    book.table("Only in EMSIS", RECO_COLUMNS, keys.filter(pl.col("status") == ONLY_EMSIS), review_cols)
    excluded_cols = ROW_COLUMNS[:2] + [("Excluded by rule", "excluded_rule", "text")] + ROW_COLUMNS[2:]
    book.table("Excluded", excluded_cols, _row_frame(result, "excluded"))
    book.table("Missing ID", ROW_COLUMNS, _row_frame(result, "missing"))
    book.wb.close()
