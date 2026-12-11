"""Load and check the SAP bank GL dump and a bank statement.

Both become plain lists of line dicts (a month is a few thousand lines), which keeps the
matching passes simple and lets the API rebuild summaries from stored lines.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from recon_core.bank.layouts import BUILTIN_LAYOUTS, Layout, locate, norm
from recon_core.io.xlsx_reader import RawGrid, read_grid
from recon_core.normalize import ValueProblem, rupees, to_bank_amount, to_iso_date
from recon_core.sources.bank import SAP_GL
from recon_core.sources.base import MAX_EXAMPLES, Problem, load_source

# Values that sit in reference columns but are not references.
_NOT_A_REF = re.compile(r"^-+$")


def _month(dates: list[str]) -> str:
    months = Counter(d[:7] for d in dates if d)
    return months.most_common(1)[0][0] if months else ""


def ref_key(value: str) -> str:
    """How references are compared: upper case, and an all-digit value without leading zeros.
    SAP keeps cheque 054825 with its zero; HDFC's Reference No shows 54825."""
    value = value.strip().upper()
    return (value.lstrip("0") or value) if value.isdigit() else value


def gl_refs(line: dict) -> list[str]:
    """Reference-like values of a SAP line: Assignment, Reference, Check Number From, Header Text."""
    refs = set()
    for name in ("assignment", "reference", "check_no", "header_text"):
        value = (line.get(name) or "").strip().upper()
        if not value or _NOT_A_REF.match(value) or " " in value:  # names such as "JATN SHAH" are not refs
            continue
        if value.isdigit() and len(value) < 5:
            continue
        refs.add(ref_key(value))
    return sorted(refs)


def bank_tokens(description: str, reference: str) -> list[str]:
    """Reference-like tokens in a bank line: the Reference No plus long alphanumeric runs in the narration."""
    tokens = {ref_key(reference)} if reference.strip() else set()
    for token in re.split(r"[^A-Za-z0-9]+", description.upper()):
        if len(token) >= 8 and any(c.isdigit() for c in token):
            tokens.add(ref_key(token))
    return sorted(tokens)


def cheque_number(line: dict) -> str:
    """A physical cheque's number (SAP Check Number From, 1-8 digits) without leading zeros, else "".
    Longer values in that field are e-payment references, not cheques."""
    value = (line.get("check_no") or "").strip()
    return value.lstrip("0") if value.isdigit() and len(value) <= 8 and value.strip("0") else ""


def doc_numbers_in(description: str) -> list[str]:
    """10-digit numbers in a narration: candidates for the SAP document number."""
    return sorted(set(re.findall(r"(?<!\d)\d{10}(?!\d)", description)))


@dataclass
class GlData:
    file_name: str
    sha256: str
    lines: list[dict]
    totals_row_paise: int | None
    month: str
    problems: list[Problem] = field(default_factory=list)

    @property
    def movement(self) -> int:
        return sum(line["amount"] for line in self.lines)

    def summary(self) -> dict:
        return {"rows": len(self.lines), "month": self.month.replace("-", ""), "net_paise": self.movement,
                "duration_x100": 0, "accounts": sorted({l["gl_account"] for l in self.lines})}


@dataclass
class BankStatement:
    file_name: str
    sha256: str
    bank: str
    lines: list[dict]
    opening_paise: int
    closing_paise: int
    month: str
    problems: list[Problem] = field(default_factory=list)
    layout: Layout | None = None  # as used, with the balance mode resolved

    @property
    def movement(self) -> int:
        return sum(line["amount"] for line in self.lines)

    def summary(self) -> dict:
        return {"rows": len(self.lines), "month": self.month.replace("-", ""), "net_paise": self.movement,
                "duration_x100": 0, "opening_paise": self.opening_paise, "closing_paise": self.closing_paise}


OTHER_MONTH_LINES = 10  # lines dated in another month that an export may still carry
OTHER_MONTH_SHARE = 0.01


def load_gl(path: str | Path, check_month: bool = True) -> GlData:
    """`check_month`: a monthly run wants one month; a weekly run may cross a month end."""
    data = load_source(path, SAP_GL)
    problems = list(data.problems)
    if "entry_date" in data.absent:
        problems.append(Problem("warning", "The SAP export has no 'Entry Date' column: lines are matched on "
                                           "Posting Date instead. Add Entry Date to the export layout"))
    lines: list[dict] = []
    totals: int | None = None
    for row in data.frame.iter_rows(named=True):
        if not row["doc_no"]:
            if row["amount"]:  # SAP's grand-total line at the bottom of the export
                totals = row["amount"]
            continue
        line = {k: row[k] for k in SAP_GL.fields}
        line["date"] = line["entry_date"] or line["posting_date"]  # the matching date
        line.update(id=f"G{len(lines) + 1}", side="sap", excel_row=row["excel_row"], prior=False)
        line["refs"] = gl_refs(line)
        lines.append(line)

    movement = sum(l["amount"] for l in lines)
    if totals is not None and totals != movement:
        problems.append(Problem("error", f"SAP totals row (Rs {rupees(totals)}) does not equal the sum of lines "
                                         f"(Rs {rupees(movement)}); the export may be incomplete"))
    months = Counter(l["date"][:7] for l in lines if l["date"])
    if len(months) > 1 and check_month:
        detail = ", ".join(f"{m}: {n} lines" for m, n in sorted(months.items()))
        main, count = months.most_common(1)[0]
        others = sum(months.values()) - count
        if others <= max(OTHER_MONTH_LINES, len(lines) * OTHER_MONTH_SHARE):  # e.g. a few 31 March postings in April
            problems.append(Problem("warning", f"{others} SAP lines are dated outside {main} ({detail}); they are "
                                               "part of this export, so they are reconciled with this month"))
        else:
            problems.append(Problem("error", f"SAP export covers more than one month ({detail})"))
    if not lines:
        problems.append(Problem("error", "SAP export has no line items"))
    blank_refs = sum(1 for l in lines if not l["refs"])
    if blank_refs:
        problems.append(Problem("warning", f"{blank_refs} SAP lines carry no usable reference (Assignment holds a "
                                           "name or is blank); they can only match on document number or amount"))
    return GlData(data.file_name, data.sha256, lines, totals, _month([l["date"] for l in lines]), problems)


OPENING_LABELS = {"opening balance", "balance b f", "b f", "brought forward", "balance brought forward"}
CLOSING_LABELS = {"closing balance", "balance c f", "c f", "carried forward", "balance carried forward"}
TOTAL_LABELS = {"total", "totals", "grand total"}
_PLACEHOLDER = re.compile(r"^([-–—.]+|n/?a|nil|none)$", re.IGNORECASE)  # banks' way of writing "no reference"
PER_ROW_SHARE = 0.8  # a balance on at least this share of transactions means a running balance per row


@dataclass
class _Txn:
    excel_row: int
    date: str
    value_date: str
    description: str
    reference: str
    branch: str
    amount: int
    balance: int | None


def _unreadable(bad: dict[str, list[str]]) -> list[Problem]:
    out = []
    for header, examples in bad.items():
        more = f" (+{len(examples) - MAX_EXAMPLES} more)" if len(examples) > MAX_EXAMPLES else ""
        out.append(Problem("error", f"'{header}' has {len(examples)} unreadable values: "
                                    f"{'; '.join(examples[:MAX_EXAMPLES])}{more}"))
    return out


def _check_running_balance(txns: list[_Txn], problems: list[Problem]) -> tuple[list[_Txn], int, int]:
    """Prove the amounts against the bank's running balance; newest-first files are turned around.
    Returns the transactions oldest first with the opening and closing balance."""
    def fits(ordered: list[_Txn]) -> tuple[int, int]:  # balance steps that agree, then dates in order
        pairs = list(zip(ordered, ordered[1:]))
        return (sum(1 for a, b in pairs if a.balance + b.amount == b.balance),
                sum(1 for a, b in pairs if a.date <= b.date))

    if len(txns) > 1 and fits(txns[::-1]) > fits(txns):
        txns = txns[::-1]
    breaks = [(a, b) for a, b in zip(txns, txns[1:]) if a.balance + b.amount != b.balance]
    if breaks:
        a, b = breaks[0]
        problems.append(Problem(
            "error",
            f"The running balance does not follow the amounts at {len(breaks)} of {len(txns)} rows. First at row "
            f"{b.excel_row}: Rs {rupees(a.balance)} {'+' if b.amount >= 0 else '-'} Rs {rupees(abs(b.amount))} should "
            f"give Rs {rupees(a.balance + b.amount)}, the statement shows Rs {rupees(b.balance)}. Check that debit and "
            "credit are the right way round, or rows may be missing.",
        ))
    return txns, txns[0].balance - txns[0].amount, txns[-1].balance


def load_statement(path: str | Path, layout: Layout | str = "hdfc", grid: RawGrid | None = None,
                   check_month: bool = True) -> BankStatement:
    """Read a bank statement in a known layout into statement lines and prove it against its own balances."""
    if isinstance(layout, str):
        layout = BUILTIN_LAYOUTS[layout]
    grid = grid or read_grid(path)
    found = locate(grid, layout)
    col = found.index
    rows = found.sheet.rows
    header_keys = [norm(h) for h in found.headers]
    problems: list[Problem] = []
    bad: dict[str, list[str]] = {}

    def cell(row, role) -> str:
        i = col.get(role)
        return (row[i] or "") if i is not None and i < len(row) else ""

    def money(row, role, excel_row) -> int:
        text = cell(row, role)
        try:
            return to_bank_amount(text)
        except ValueProblem:
            bad.setdefault(layout.columns[role], []).append(f"row {excel_row}: {text!r}")
            return 0

    txns: list[_Txn] = []
    markers: list[tuple[int, str, int]] = []  # excel row, "opening" / "closing", balance
    totals: tuple[int, int] | None = None
    skipped = continued = 0
    amount_roles = [r for r in ("debit", "credit", "amount") if r in col]

    for offset, row in enumerate(rows[found.first_data_row:]):
        excel_row = found.first_data_row + offset + 1
        if not any(row):
            continue
        keys = [norm(c) for c in row]
        if keys[:len(header_keys)] == header_keys[:len(keys)]:  # heading repeated on every page
            skipped += 1
            continue
        desc = cell(row, "description")
        label = norm(desc)
        if label in OPENING_LABELS | CLOSING_LABELS:
            text = cell(row, "balance")
            try:
                markers.append((excel_row, "opening" if label in OPENING_LABELS else "closing", to_bank_amount(text)))
            except ValueProblem:
                problems.append(Problem("error", f"row {excel_row}: unreadable {desc} {text!r}"))
            continue
        if any(k in TOTAL_LABELS for k in keys) and not cell(row, "date"):
            if layout.amount_style == "separate":
                totals = (money(row, "credit", excel_row), money(row, "debit", excel_row))
            continue
        date_text = cell(row, "date")
        has_amount = any(cell(row, r) for r in amount_roles)
        if not date_text and not has_amount:
            if desc and txns and not any(cell(row, r) for r in ("reference", "balance")):
                txns[-1].description = f"{txns[-1].description} {desc}"  # narration wrapped onto the next row
                continued += 1
            else:
                skipped += 1
            continue
        try:
            date = to_iso_date(date_text)
        except ValueProblem:
            if not has_amount:  # a note or legend under the transactions
                skipped += 1
                continue
            bad.setdefault(layout.columns["date"], []).append(f"row {excel_row}: {date_text!r}")
            date = ""
        try:
            value_date = to_iso_date(cell(row, "value_date")) or date
        except ValueProblem:
            bad.setdefault(layout.columns["value_date"], []).append(f"row {excel_row}: {cell(row, 'value_date')!r}")
            value_date = date

        if layout.amount_style == "separate":
            credit, debit = money(row, "credit", excel_row), money(row, "debit", excel_row)
            if credit and debit:
                problems.append(Problem("error", f"row {excel_row}: both debit and credit are filled in"))
            amount = credit - abs(debit)  # some exports show debits positive, some negative
        elif layout.amount_style == "amount_drcr":
            value, flag = abs(money(row, "amount", excel_row)), cell(row, "drcr").strip(" .").upper()
            if flag[:1] not in ("D", "C"):
                bad.setdefault(layout.columns["drcr"], []).append(f"row {excel_row}: {cell(row, 'drcr')!r}")
            amount = -value if flag.startswith("D") else value
        else:
            amount = money(row, "amount", excel_row) * (-1 if layout.invert_sign else 1)
        balance = money(row, "balance", excel_row) if cell(row, "balance") else None
        reference = cell(row, "reference")
        txns.append(_Txn(excel_row, date, value_date, desc, "" if _PLACEHOLDER.match(reference) else reference,
                         cell(row, "branch"), amount, balance))

    problems = _unreadable(bad) + problems
    mode = layout.balance_mode
    if mode == "auto":
        with_balance = sum(1 for t in txns if t.balance is not None)
        mode = ("per_row" if txns and with_balance >= PER_ROW_SHARE * len(txns)
                else "marker_rows" if markers else "none")

    opening: int | None = None
    closing: int | None = None
    if mode == "per_row":
        missing = [t.excel_row for t in txns if t.balance is None]
        if missing:
            problems.append(Problem("error", f"{len(missing)} transactions have no balance (rows "
                                             f"{', '.join(map(str, missing[:MAX_EXAMPLES]))}); the running balance "
                                             "cannot be checked"))
        elif txns:
            txns, opening, closing = _check_running_balance(txns, problems)
        for excel_row, kind, value in markers:  # opening / closing rows, where given, must agree
            expected = opening if kind == "opening" else closing
            if expected is not None and value != expected:
                problems.append(Problem("error", f"row {excel_row}: {kind} balance Rs {rupees(value)} does not agree "
                                                 f"with the transactions (Rs {rupees(expected)})"))
    elif markers:
        # Balance rows between the transactions (HDFC): each must equal the previous balance plus the
        # transactions in between, so a missing row is caught.
        events = sorted([(t.excel_row, "txn", t.amount) for t in txns] + [(r, k, v) for r, k, v in markers])
        running: int | None = None
        last_row = None
        for excel_row, kind, value in events:
            if kind == "txn":
                if running is not None:
                    running += value
                continue
            if running is not None and value != running:
                problems.append(Problem(
                    "error",
                    f"Balance break between rows {last_row} and {excel_row}: expected Rs {rupees(running)}, "
                    f"statement shows Rs {rupees(value)}. Rows may be missing.",
                ))
            if opening is None and kind == "opening":
                opening = value
            if kind == "closing":
                closing = value
            running, last_row = value, excel_row
    else:
        problems.append(Problem("warning", "This statement has no balance column, so the Hub cannot prove that no "
                                           "rows are missing. Download it with the balance if the bank allows."))

    lines: list[dict] = []
    for t in txns:
        line = {
            "id": f"B{len(lines) + 1}", "side": "bank", "excel_row": t.excel_row, "date": t.date,
            "value_date": t.value_date, "amount": t.amount, "description": t.description,
            "reference": t.reference, "branch": t.branch,
        }
        line["tokens"] = bank_tokens(t.description, t.reference)
        line["doc_numbers"] = doc_numbers_in(t.description)
        lines.append(line)

    if not lines:
        problems.append(Problem("error", "Bank statement has no transactions"))
    credits = sum(l["amount"] for l in lines if l["amount"] > 0)
    debits = sum(l["amount"] for l in lines if l["amount"] < 0)
    if totals is not None and (totals[0] != credits or -abs(totals[1]) != debits):
        problems.append(Problem("error", f"Statement Total row (Cr {rupees(totals[0])}, Dr {rupees(totals[1])}) "
                                         f"does not equal the lines (Cr {rupees(credits)}, Dr {rupees(debits)})"))
    if skipped:
        problems.append(Problem("warning", f"{skipped} rows that are not transactions were left out (notes, "
                                           "legends or repeated headings)"))
    if continued:
        problems.append(Problem("warning", f"{continued} narrations continued on the next row and were joined"))
    opening = opening or 0
    if closing is None:
        closing = opening + sum(l["amount"] for l in lines)
    month = _month([l["value_date"] for l in lines])
    outside = sum(1 for l in lines if l["value_date"][:7] != month)
    if outside and check_month:
        problems.append(Problem("warning", f"{outside} statement lines have a value date outside {month} "
                                           "(for example the sweep of the last day posted next morning)"))
    return BankStatement(grid.file_name, grid.sha256, layout.bank, lines, opening, closing, month, problems,
                         layout.with_(balance_mode=mode))
