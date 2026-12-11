"""Guess the layout of a bank statement the Hub has not seen before.

Finds the header row by known column names (Txn Date, Narration, Withdrawal, Deposit, Balance...),
confirms each guess against the values underneath, and returns a pre-filled mapping for a person to
check once. Nothing here is trusted on its own: the loader's balance checks prove the mapping.
"""

from dataclasses import dataclass, field

from recon_core.bank.layouts import HEADER_SCAN_ROWS, Layout, header_cells, norm
from recon_core.bank.loaders import CLOSING_LABELS, OPENING_LABELS, TOTAL_LABELS
from recon_core.io.xlsx_reader import Cell, RawGrid, ReadProblem
from recon_core.normalize import ValueProblem, to_bank_amount, to_iso_date

SAMPLE_ROWS = 200
PREVIEW_ROWS = 12
CONTENT_SHARE = 0.9  # share of non-blank values that must look right for a column to be trusted
DRCR_VALUES = {"DR", "CR", "D", "C", "DEBIT", "CREDIT"}


def role_of_header(text: Cell) -> str | None:
    """The field a header most likely names. Order matters: 'Value Date' before 'Date',
    'Dr/Cr' before 'Debit', 'Withdrawal Amount' before 'Amount'."""
    n = norm(text)
    words = set(n.split())
    if not words:
        return None
    if "value" in words and words & {"date", "dt"}:
        return "value_date"
    if n in {"dr cr", "cr dr", "debit credit", "credit debit", "type", "txn type", "transaction type", "d c", "c d",
             "dr cr indicator", "cr dr indicator"}:
        return "drcr"
    if words & {"balance", "bal"}:
        return "balance"
    if words & {"withdrawal", "withdrawals", "withdrawl", "debit", "debits", "dr", "payments"}:
        return "debit"
    if words & {"deposit", "deposits", "credit", "credits", "cr", "receipts"}:
        return "credit"
    if words & {"narration", "description", "particulars", "remarks", "details", "desc"}:
        return "description"
    if words & {"ref", "reference", "chq", "cheque", "check", "utr", "instrument", "refno"} or n.startswith("chq"):
        return "reference"
    if words & {"amount", "amt"}:
        return "amount"
    if words & {"date", "dt"}:
        return "date"
    if "branch" in words or n == "sol":
        return "branch"
    return None


_LABELS = TOTAL_LABELS | OPENING_LABELS | CLOSING_LABELS


def _share(values: list[str], test) -> float:
    filled = [v for v in values if v and norm(v) not in _LABELS]  # 'Total' in an amount column is a label
    return sum(1 for v in filled if test(v)) / len(filled) if filled else 0.0


def _is_date(text: str) -> bool:
    try:
        return bool(to_iso_date(text))
    except ValueProblem:
        return False


def _is_money(text: str) -> bool:
    try:
        to_bank_amount(text)
        return True
    except ValueProblem:
        return False


def _is_drcr(text: str) -> bool:
    return text.strip(" .").upper() in DRCR_VALUES


EMPTY_ALLOWED = {"debit", "credit", "balance", "value_date"}  # e.g. a month with no deposits at all
CONTENT_TESTS = {"date": _is_date, "value_date": _is_date, "debit": _is_money, "credit": _is_money,
                 "amount": _is_money, "balance": _is_money, "drcr": _is_drcr}


@dataclass
class Detection:
    sheet: str
    header_row: int  # spreadsheet row number (1-based) of the first header row
    header_rows: int
    headers: list[str]
    sample: list[list[str]]  # the first data rows, aligned with headers
    columns: dict[str, int] = field(default_factory=dict)  # role -> column number
    confidence: dict[str, str] = field(default_factory=dict)  # role -> "high" | "low"

    def to_json(self) -> dict:
        return {"sheet": self.sheet, "header_row": self.header_row, "header_rows": self.header_rows,
                "headers": self.headers, "sample": self.sample, "columns": self.columns,
                "confidence": self.confidence}


def _header_score(cells: list[str]) -> int:
    return len({r for r in (role_of_header(c) for c in cells) if r})


def _looks_like_data(row: list[Cell]) -> bool:
    return any(c and (_is_date(c) or (_is_money(c) and any(ch.isdigit() for ch in c))) for c in row)


def _two_row_header(rows: list[list[Cell]], i: int) -> bool:
    """Headings split over two rows ('Txn' over 'Date'): both rows name at least one field, neither holds data."""
    if i + 1 >= len(rows):
        return False
    pair = rows[i], rows[i + 1]
    return all(_header_score([c or "" for c in r]) >= 1 and not _looks_like_data(r) for r in pair)


def detect(grid: RawGrid) -> Detection:
    best: tuple[int, int, int, int] | None = None  # score, -header rows, sheet, row
    for s, sheet in enumerate(grid.sheets):
        for i in range(min(HEADER_SCAN_ROWS, len(sheet.rows))):
            for count in (1, 2):
                if count == 2 and not _two_row_header(sheet.rows, i):
                    continue
                score = _header_score(header_cells(sheet.rows, i, count))
                if best is None or (score, -count) > best[:2]:
                    best = (score, -count, s, i)
    if best is None or best[0] < 3:
        raise ReadProblem(f"{grid.file_name}: could not find the column headings (date, narration, amounts) in the "
                          f"first {HEADER_SCAN_ROWS} rows. Is this the bank statement export?")
    _, neg_count, s, i = best
    sheet, count = grid.sheets[s], -neg_count
    headers = header_cells(sheet.rows, i, count)
    data = [r for r in sheet.rows[i + count:] if sum(1 for c in r if c) >= 2][:SAMPLE_ROWS]

    def column(c: int) -> list[str]:
        return [(r[c] or "") if c < len(r) else "" for r in data]

    columns: dict[str, int] = {}
    confidence: dict[str, str] = {}
    for c, header in enumerate(headers):
        role = role_of_header(header)
        if role is None or role in columns:
            continue
        test = CONTENT_TESTS.get(role)
        values = column(c)
        if test and _share(values, test) < CONTENT_SHARE:
            empty = not any(v and norm(v) not in _LABELS for v in values)
            if not (empty and role in EMPTY_ALLOWED):
                continue  # the name fits but the values do not
        columns[role] = c
        confidence[role] = "high"

    used = set(columns.values())
    if "date" not in columns:  # fall back on content: the first column full of dates
        for c in range(len(headers)):
            if c not in used and _share(column(c), _is_date) >= CONTENT_SHARE:
                columns["date"], confidence["date"] = c, "low"
                used.add(c)
                break
    if "description" not in columns:  # the column with the longest text
        lengths = {c: sum(len(v) for v in column(c)) for c in range(len(headers)) if c not in used}
        if lengths:
            c = max(lengths, key=lengths.get)
            columns["description"], confidence["description"] = c, "low"

    width = len(headers)
    sample = [[(r[c] or "") if c < len(r) else "" for c in range(width)] for r in data[:PREVIEW_ROWS]]
    return Detection(sheet.name, i + 1, count, headers, sample, columns, confidence)


def amount_style(columns: dict[str, int] | dict[str, str]) -> str:
    if "debit" in columns and "credit" in columns:
        return "separate"
    if "amount" in columns and "drcr" in columns:
        return "amount_drcr"
    return "signed"


def draft_layout(detection: Detection, columns: dict[str, int], name: str, bank: str,
                 invert_sign: bool = False) -> Layout:
    """A layout from a detection and the columns a person chose (role -> column number)."""
    headers = detection.headers
    bad = [str(c) for c in columns.values() if not 0 <= c < len(headers) or not norm(headers[c])]
    if bad:
        raise ValueError(f"Columns without a heading cannot be used: {', '.join(bad)}")
    return Layout(
        name=name.strip(), bank=bank.strip(), headers=tuple(headers),
        columns={role: headers[c] for role, c in columns.items()},
        amount_style=amount_style(columns), balance_mode="auto", header_rows=detection.header_rows,
        invert_sign=invert_sign,
    )
