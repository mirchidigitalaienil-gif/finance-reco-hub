"""Synthetic SAP bank GL dumps and bank statements shaped like the real exports. No real data."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import xlsxwriter

GL_HEADERS = [
    "Check Number From", "G/L Account", "Assignment", "Posting Date", "Document Number", "Business Area",
    "Document Header Text", "Posting Key", "Document Type", "Amount in Local Currency", "Offsetting Account",
    "G/L Acct Long Text", "Text", "Document Date", "User Name", "Entry Date", "Clearing Document",
    "Clearing Date", "Profit Center", "Cost Center", "Reference",
]
BANK_HEADERS = ["Book Date", "Description", "Ledger Balance", "Credit", "Debit", "Value Date",
                "Reference No", "Transaction Branch"]


@dataclass
class Gl:
    doc: str
    date: str  # YYYY-MM-DD
    amount: float  # negative = payment
    assignment: str = ""
    text: str = ""
    doc_type: str = "ZP"
    check_no: str = ""
    reference: str = ""
    clearing: str = ""
    party: str = "VENDOR LTD"
    gl_account: str = "34201512"
    entry_date: str = ""  # SAP's Entry Date (the matching date); the posting date when blank


@dataclass
class Bank:
    date: str
    description: str
    amount: float  # negative = debit
    reference: str = ""
    value_date: str = ""


def write_gl(path: str | Path, lines: list[Gl], totals: float | None = None) -> Path:
    path = Path(path)
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("Data")
    ws.write_row(0, 0, GL_HEADERS)
    for r, l in enumerate(lines, start=1):
        row = {
            "Check Number From": l.check_no, "G/L Account": l.gl_account, "Assignment": l.assignment,
            "Posting Date": f"{l.date} 00:00:00", "Document Number": l.doc, "Business Area": "1012",
            "Document Header Text": l.text[:25], "Posting Key": "50" if l.amount < 0 else "40",
            "Document Type": l.doc_type, "Amount in Local Currency": l.amount, "Offsetting Account": "20000001",
            "G/L Acct Long Text": l.party, "Text": l.text, "Document Date": f"{l.date} 00:00:00",
            "User Name": "TESTUSER", "Entry Date": f"{l.entry_date or l.date} 00:00:00", "Clearing Document": l.clearing,
            "Clearing Date": "", "Profit Center": "", "Cost Center": "", "Reference": l.reference,
        }
        for c, h in enumerate(GL_HEADERS):
            value = row[h]
            ws.write_number(r, c, value) if isinstance(value, float | int) else ws.write_string(r, c, str(value))
    total = round(sum(l.amount for l in lines), 2) if totals is None else totals
    ws.write_number(len(lines) + 1, GL_HEADERS.index("Amount in Local Currency"), total)
    wb.close()
    return path


def write_hdfc(path: str | Path, lines: list[Bank], opening: float = 0.0, *, drop_row: int | None = None,
               total_credit: float | None = None) -> Path:
    """Statement with a daily 'Opening Balance' row, a final 'Closing Balance' and a 'Total' row.
    `drop_row` removes one transaction after balances are computed (simulates a broken export)."""
    path = Path(path)
    by_day: dict[str, list[Bank]] = defaultdict(list)
    for l in lines:
        by_day[l.date].append(l)
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("Statement")
    ws.write_row(0, 0, BANK_HEADERS)
    r, balance, n = 1, opening, 0
    for day in sorted(by_day):
        ws.write_row(r, 0, [f"{day} 00:00:00", "Opening Balance", round(balance, 2)])
        r += 1
        for l in by_day[day]:
            balance += l.amount
            if drop_row is not None and n == drop_row:
                n += 1
                continue
            n += 1
            credit, debit = (l.amount, None) if l.amount > 0 else (None, l.amount)
            ws.write_row(r, 0, [f"{l.date} 00:00:00", l.description, None, credit, debit,
                                f"{l.value_date or l.date} 00:00:00", l.reference, "NETBANK, MUMBAI"])
            r += 1
    last = max(by_day) if by_day else "2026-08-31"
    ws.write_row(r, 0, [f"{last} 00:00:00", "Closing Balance", round(balance, 2)])
    credits = round(sum(l.amount for l in lines if l.amount > 0), 2)
    debits = round(sum(l.amount for l in lines if l.amount < 0), 2)
    ws.write_row(r + 1, 0, [None, None, "Total", credits if total_credit is None else total_credit, debits])
    wb.close()
    return path


# ---------- other banks' export styles (made-up layouts modelled on common Indian bank downloads) ----------

def _inr(value: float) -> str:
    """Indian digit grouping: 1234567.5 -> '12,34,567.50'."""
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join(groups + [tail]) + "." + frac


def _dmy(day: str, fmt: str) -> str:
    from datetime import date as _date
    return _date.fromisoformat(day).strftime(fmt)


def _statement_rows(style: str, lines: list[Bank], opening: float, drop_row: int | None):
    """(preamble rows, header rows, data rows, footer rows) for one style; balances run oldest first."""
    balance, data = opening, []
    for n, l in enumerate(lines):
        balance = round(balance + l.amount, 2)
        if n == drop_row:
            continue
        out, into = (-l.amount if l.amount < 0 else 0.0), (l.amount if l.amount > 0 else 0.0)
        vd = l.value_date or l.date
        if style == "icici":
            data.append([str(len(data) + 1), _dmy(vd, "%d/%m/%Y"), _dmy(l.date, "%d/%m/%Y"), l.reference or "-",
                         l.description, out, into, balance])
        elif style == "sbi":
            data.append([_dmy(l.date, "%d %b %Y"), _dmy(vd, "%d %b %Y"), l.description, l.reference,
                         _inr(out) if out else "", _inr(into) if into else "", _inr(balance)])
        elif style == "axis":
            data.append([_dmy(l.date, "%d-%m-%Y"), l.reference, l.description, f"{abs(l.amount):.2f}",
                         "DR" if l.amount < 0 else "CR", f"{balance:.2f}", "1234"])
        elif style == "kotak":
            data.append([str(len(data) + 1), _dmy(l.date, "%d-%b-%Y"), _dmy(vd, "%d-%b-%Y"), l.description,
                         l.reference, _inr(out) if out else "", _inr(into) if into else "",
                         f"{_inr(abs(balance))} {'Dr' if balance < 0 else 'Cr'}"])
        elif style == "semicolon":
            data.append([_dmy(l.date, "%d.%m.%Y"), l.description, l.reference, f"{l.amount:.2f}", f"{balance:.2f}"])
        elif style == "html":
            data.append([_dmy(l.date, "%d/%m/%Y"), l.description, l.reference, _inr(out) if out else "",
                         _inr(into) if into else "", _inr(balance)])
    if style == "icici":
        return ([["DETAILED STATEMENT"], ["Account Number", "XXXXXXXX1234 ( INR ) - TEST COMPANY LTD"], [],
                 ["Transactions List - TEST COMPANY LTD (INR) - XXXXXXXX1234"]],
                [["S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
                  "Withdrawal Amount (INR )", "Deposit Amount (INR )", "Balance (INR )"]],
                data, [[], ["Legends Used in Account Statement"], ["INF - Internet Fund Transfer"]])
    if style == "sbi":
        return ([["Account Name", ":", "TEST COMPANY LTD"], ["Account Number", ":", "XXXXXXX5678"], []],
                [["Txn", "Value", "Description", "Ref No./Cheque", "Debit", "Credit", "Balance"],
                 ["Date", "Date", None, "No.", None, None, None]],
                data, [["**This is a computer generated statement and does not require a signature"]])
    if style == "axis":
        return ([["Name :- TEST COMPANY LTD"], ["Statement of Account No - 912020000000000 for the period"]],
                [["Tran Date", "CHQNO", "PARTICULARS", "Amount", "DR/CR", "BAL", "SOL"]], data, [])
    if style == "kotak":
        return ([["Account Statement"], ["Period", "01-Aug-2026 to 31-Aug-2026"]],
                [["Sl. No.", "Transaction Date", "Value Date", "Description", "Chq / Ref No.", "Debit", "Credit",
                  "Balance"]], data[::-1], [])  # newest first
    if style == "semicolon":
        return [], [["Date", "Narration", "Reference", "Amount", "Balance"]], data, []
    if style == "html":
        return ([["Statement of account"], ["Customer", "TEST COMPANY LTD"]],
                [["Txn Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]],
                data, [["Opening balance and totals are as per bank records"]])
    raise ValueError(f"unknown style {style!r}")


STYLES = ("icici", "sbi", "axis", "kotak", "semicolon", "html")
STYLE_SUFFIX = {"icici": ".xlsx", "sbi": ".xlsx", "axis": ".csv", "kotak": ".xlsx", "semicolon": ".csv",
                "html": ".xls"}


def write_statement(path: str | Path, lines: list[Bank], style: str, opening: float = 0.0, *,
                    drop_row: int | None = None) -> Path:
    """Write `lines` (oldest first) as a statement in one of STYLES. `drop_row` leaves one transaction out
    after balances are computed, like a broken export."""
    import csv
    import html

    path = Path(path)
    preamble, headers, data, footer = _statement_rows(style, lines, opening, drop_row)
    rows = preamble + headers + data + footer
    if style in ("axis", "semicolon"):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, delimiter=";" if style == "semicolon" else ",")
            writer.writerows([[("" if c is None else c) for c in r] for r in rows])
    elif style == "html":
        cells = "".join("<tr>" + "".join(f"<td>{html.escape('' if c is None else str(c))}</td>" for c in r) + "</tr>"
                        for r in rows)
        path.write_text(f"<html><body><table border='1'>{cells}</table></body></html>", encoding="utf-8")
    else:
        wb = xlsxwriter.Workbook(str(path))
        ws = wb.add_worksheet("Statement")
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                if isinstance(value, float | int):
                    ws.write_number(r, c, value)
                elif value is not None:
                    ws.write_string(r, c, value)
        wb.close()
    return path
