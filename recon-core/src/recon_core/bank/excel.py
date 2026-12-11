"""Bank reconciliation workbook: BRS, open items, brought-forward items, proposed entries, flagged and all
matches; and the open items register on its own."""

from datetime import datetime
from typing import BinaryIO

import xlsxwriter


class _Book:
    def __init__(self, target):
        self.wb = xlsxwriter.Workbook(target, {"in_memory": True})
        self.title = self.wb.add_format({"bold": True, "font_size": 14})
        self.bold = self.wb.add_format({"bold": True})
        self.head = self.wb.add_format({"bold": True, "bg_color": "#FFE699", "border": 1, "text_wrap": True})
        self.money = self.wb.add_format({"num_format": "#,##0.00;[Red]-#,##0.00"})
        self.money_bold = self.wb.add_format({"num_format": "#,##0.00;[Red]-#,##0.00", "bold": True, "top": 1})
        self.ok = self.wb.add_format({"font_color": "#006100", "bg_color": "#C6EFCE"})
        self.bad = self.wb.add_format({"font_color": "#9C0006", "bg_color": "#FFC7CE"})

    def money_cell(self, ws, r, c, paise, bold=False):
        if paise is None:
            ws.write_string(r, c, "not entered")
        else:
            ws.write_number(r, c, paise / 100, self.money_bold if bold else self.money)

    def table(self, name, columns, rows):
        """columns: (header, getter, kind) with kind in text | money | int."""
        ws = self.wb.add_worksheet(name)
        for c, (header, _, _) in enumerate(columns):
            ws.write(0, c, header, self.head)
        for r, row in enumerate(rows, start=1):
            for c, (_, get, kind) in enumerate(columns):
                value = get(row)
                if value is None or value == "":
                    ws.write_blank(r, c, None)
                elif kind == "money":
                    ws.write_number(r, c, value / 100, self.money)
                elif kind == "int":
                    ws.write_number(r, c, value)
                else:
                    ws.write_string(r, c, str(value))
        ws.freeze_panes(1, 0)
        ws.autofilter(0, 0, max(len(rows), 1), len(columns) - 1)
        ws.set_column(0, len(columns) - 1, 16)
        return ws


def _line_ref(line: dict) -> str:
    if line["side"] == "sap":
        return line.get("assignment") or line.get("reference") or line.get("check_no") or ""
    return line.get("reference") or ""


def _line_text(line: dict) -> str:
    if line["side"] == "sap":
        return " · ".join(x for x in (line.get("party"), line.get("text") or line.get("header_text")) if x)
    return line.get("description", "")


LINE_COLUMNS = [
    ("Side", lambda l: "SAP" + (" (earlier month)" if l.get("prior") else "") if l["side"] == "sap" else "Bank" + (" (earlier month)" if l.get("prior") else ""), "text"),
    ("Sheet row", lambda l: l.get("excel_row"), "int"),
    ("Date (SAP: entry date)", lambda l: l["date"], "text"),
    ("SAP posting date", lambda l: l.get("posting_date", ""), "text"),
    ("SAP document", lambda l: l.get("doc_no", ""), "text"),
    ("Reference", _line_ref, "text"),
    ("Description / party", _line_text, "text"),
    ("Amount", lambda l: l["amount"], "money"),
]


def _bf_line(item: dict) -> dict:
    return dict(item.get("data") or {}, side=item["side"], date=item["date"], amount=item["amount"])


BF_COLUMNS = [
    ("From period", lambda i: i["origin_month"], "text"),
    ("Side", lambda i: "SAP" if i["side"] == "sap" else "Bank", "text"),
    ("Date", lambda i: i["date"], "text"),
    ("Age", lambda i: i["age"], "text"),
    ("SAP document", lambda i: (i.get("data") or {}).get("doc_no", ""), "text"),
    ("Reference", lambda i: _line_ref(_bf_line(i)), "text"),
    ("Description / party", lambda i: _line_text(_bf_line(i)), "text"),
    ("Amount", lambda i: i["amount"], "money"),
    ("Why it is open", lambda i: i["category"], "text"),
    ("Decision", lambda i: i.get("decision"), "text"),
    ("Comment", lambda i: i.get("comment"), "text"),
]


def write_register_excel(target: str | BinaryIO, *, account: str, as_of: str, items: list[dict]) -> None:
    """The open items register of an account: every item still open, with its age and decision."""
    book = _Book(target)
    ws = book.wb.add_worksheet("Summary")
    ws.set_column(0, 0, 40)
    ws.set_column(1, 2, 20)
    ws.write(0, 0, f"Open items register · {account} · as at {as_of}", book.title)
    ws.write_row(2, 0, ["", "Items", "Amount"], book.head)
    r = 3
    for side, label in (("sap", "In SAP, not yet in the bank"), ("bank", "In the bank, not yet in SAP")):
        group = [i for i in items if i["side"] == side]
        ws.write(r, 0, label, book.bold)
        ws.write_number(r, 1, len(group))
        book.money_cell(ws, r, 2, sum(i["amount"] for i in group))
        r += 1
    book.table("Open items", BF_COLUMNS, items)
    book.wb.close()


def write_bank_excel(
    target: str | BinaryIO,
    *,
    account: str,
    month: str,
    lines: list[dict],
    matches: list[dict],
    summary: dict,
    run_info: dict | None = None,
    reviews: dict[str, dict] | None = None,
    brought_forward: list[dict] | None = None,
) -> None:
    """`reviews` maps 'line:<id>' / 'match:<id>' to {"decision", "comment"}; `brought_forward` lists earlier
    months' items still open at this month's end (they are in the BRS but are not this month's lines)."""
    run_info, reviews, brought_forward = run_info or {}, reviews or {}, brought_forward or []
    bf = summary["brs"].get("brought_forward") or {}
    book = _Book(target)
    by_id = {l["id"]: l for l in lines}
    brs = summary["brs"]

    ws = book.wb.add_worksheet("BRS")
    ws.set_column(0, 0, 62)
    ws.set_column(1, 3, 20)
    ws.write(0, 0, f"Bank Reconciliation Statement · {account} · {month}", book.title)
    r = 2
    for label, value in [("Generated", run_info.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M")),
                         ("Run ID", str(run_info.get("run_id", ""))), ("Prepared by", run_info.get("run_by", "")),
                         ("SAP file", run_info.get("sap_file", "")), ("Bank file", run_info.get("bank_file", ""))]:
        ws.write(r, 0, label, book.bold)
        ws.write(r, 1, value)
        r += 1
    r += 1
    ws.write(r, 0, "Balance as per bank statement", book.bold)
    book.money_cell(ws, r, 1, brs["bank_closing"], bold=True)
    r += 1
    ws.write(r, 0, "Add: entries in SAP not yet in the bank", book.bold)
    r += 1
    for item in brs["open_sap"]:
        ws.write(r, 0, f"   {item['category']} ({item['lines']})")
        book.money_cell(ws, r, 1, item["amount"])
        r += 1
    if (bf.get("sap") or {}).get("lines"):
        ws.write(r, 0, f"   Brought forward from earlier months ({bf['sap']['lines']}, see the Brought forward sheet)")
        book.money_cell(ws, r, 1, bf["sap"]["amount"])
        r += 1
    ws.write(r, 0, "Less: entries in the bank not yet in SAP", book.bold)
    r += 1
    for item in brs["open_bank"]:
        ws.write(r, 0, f"   {item['category']} ({item['lines']})")
        book.money_cell(ws, r, 1, -item["amount"])
        r += 1
    if (bf.get("bank") or {}).get("lines"):
        ws.write(r, 0, f"   Brought forward from earlier months ({bf['bank']['lines']}, see the Brought forward sheet)")
        book.money_cell(ws, r, 1, -bf["bank"]["amount"])
        r += 1
    ws.write(r, 0, "Add: differences inside matched pairs (rounding)")
    book.money_cell(ws, r, 1, brs["match_differences"])
    r += 1
    if brs.get("earlier_match_differences"):
        ws.write(r, 0, "Add: rounding inside matched pairs of earlier months")
        book.money_cell(ws, r, 1, brs["earlier_match_differences"])
        r += 1
    ws.write(r, 0, "Balance as per SAP books (from reconciliation)", book.bold)
    book.money_cell(ws, r, 1, brs["implied_sap_closing"], bold=True)
    r += 1
    ws.write(r, 0, "Balance as per SAP books (opening + movement)", book.bold)
    book.money_cell(ws, r, 1, brs["sap_closing"], bold=True)
    r += 1
    ws.write(r, 0, "Difference", book.bold)
    if brs["difference"] is None:
        ws.write(r, 1, f"enter SAP opening balance; implied opening Rs {brs['implied_sap_opening'] / 100:,.2f}")
    else:
        ws.write_number(r, 1, brs["difference"] / 100, book.ok if brs["difference"] == 0 else book.bad)
    aside = brs.get("set_aside") or {}
    if (aside.get("sap") or {}).get("lines") or (aside.get("bank") or {}).get("lines"):
        r += 1
        ws.write(r, 0, f"Not in this BRS: {aside['sap']['lines']} SAP lines (Rs {aside['sap']['amount'] / 100:,.2f}) and "
                       f"{aside['bank']['lines']} bank lines (Rs {aside['bank']['amount'] / 100:,.2f}) set aside by Finance; "
                       "they stay in the balances until SAP is corrected (see Open items)")
    r += 2
    ws.write_row(r, 0, ["Matching level", "Matches", "Lines"], book.head)
    for level in summary["levels"]:
        r += 1
        ws.write_row(r, 0, [level["level"], level["matches"], level["lines"]])
    r += 2
    ws.write_row(r, 0, ["Control check", "Expected", "Actual", "Result"], book.head)
    for c in summary["controls"]:
        r += 1
        ws.write(r, 0, c["name"])
        is_money = "line" not in c["name"].lower()  # line-count checks are counts, the rest are rupees
        for col, key in ((1, "expected"), (2, "actual")):
            book.money_cell(ws, r, col, c[key]) if is_money else ws.write_number(r, col, c[key])
        ws.write(r, 3, "OK" if c["ok"] else "FAILED", book.ok if c["ok"] else book.bad)

    open_lines = [l for l in lines if not l.get("match_id")]
    review_cols = [
        ("Review", lambda l: (reviews.get(f"line:{l['id']}") or {}).get("decision"), "text"),
        ("Comment", lambda l: (reviews.get(f"line:{l['id']}") or {}).get("comment"), "text"),
    ]
    book.table("Open items", LINE_COLUMNS + [("Category", lambda l: l["category"], "text")] + review_cols,
               sorted(open_lines, key=lambda l: (l["side"], l["date"])))
    book.table("Brought forward", BF_COLUMNS, brought_forward)
    proposed = [l for l in open_lines if l.get("proposed_entry")]
    book.table("Proposed entries", LINE_COLUMNS + [("Category", lambda l: l["category"], "text"),
                                                   ("Proposed entry (post in SAP after review)",
                                                    lambda l: l["proposed_entry"], "text")], proposed)

    def match_rows(items):
        rows = []
        for m in items:
            for lid in m["gl"] + m["bank"]:
                rows.append({**by_id[lid], "_m": m})
        return rows

    match_cols = [("Match", lambda l: l["_m"]["id"], "int"), ("Level", lambda l: l["_m"]["level"], "text"),
                  ("Reason", lambda l: l["_m"]["reason"], "text"),
                  ("Flags", lambda l: ", ".join(l["_m"]["flags"]), "text")] + LINE_COLUMNS
    flagged = [m for m in matches if m["flags"]]
    book.table("Flagged matches", match_cols + [
        ("Review", lambda l: (reviews.get(f"match:{l['_m']['id']}") or {}).get("decision"), "text"),
        ("Comment", lambda l: (reviews.get(f"match:{l['_m']['id']}") or {}).get("comment"), "text"),
    ], match_rows(flagged))
    book.table("All matches", match_cols, match_rows(matches))
    book.wb.close()
