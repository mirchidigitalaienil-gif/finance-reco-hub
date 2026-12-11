"""Bank statement layouts: which column of a bank's export holds which field.

Every bank exports its statement differently (column names and order, one signed amount or separate
debit / credit columns, a running balance or opening / closing rows). A layout records that once; the
loader then turns any file in that layout into the same statement lines, so matching never changes.
"""

import re
from dataclasses import asdict, dataclass, field, replace

from recon_core.io.xlsx_reader import Cell, GridSheet, RawGrid, ReadProblem

# Fields a statement column can hold. Required: date, description and the amount (see AMOUNT_STYLES).
ROLES: dict[str, str] = {
    "date": "Transaction date",
    "value_date": "Value date",
    "description": "Narration",
    "reference": "Reference / cheque no.",
    "debit": "Debit (money out)",
    "credit": "Credit (money in)",
    "amount": "Amount (one column)",
    "drcr": "Dr / Cr flag",
    "balance": "Balance",
    "branch": "Branch",
}
AMOUNT_STYLES = {
    "separate": ("debit", "credit"),  # money out and money in in two columns
    "signed": ("amount",),  # one column, negative (or '-', '(..)', 'Dr') = money out
    "amount_drcr": ("amount", "drcr"),  # one column of amounts plus a Dr / Cr column
}
BALANCE_MODES = ("per_row", "marker_rows", "none", "auto")
HEADER_SCAN_ROWS = 40


def norm(text: Cell) -> str:
    """Header text for comparison: lower case, punctuation as spaces, 'INR' / 'Rs' dropped."""
    words = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()
    return " ".join(w for w in words if w not in {"inr", "rs"})


def header_cells(rows: list[list[Cell]], index: int, count: int) -> list[str]:
    """The header row(s) at `index` as display text; two-row headers are joined per column
    ('Value' over 'Date' -> 'Value Date'). Repeated names get ' (2)', ' (3)'."""
    width = max((len(rows[i]) for i in range(index, min(index + count, len(rows)))), default=0)
    cells = []
    for col in range(width):
        parts = [rows[i][col] for i in range(index, min(index + count, len(rows))) if col < len(rows[i])]
        cells.append(" ".join(p for p in parts if p))
    seen: dict[str, int] = {}
    unique = []
    for cell in cells:
        key = norm(cell)
        if key:
            seen[key] = seen.get(key, 0) + 1
            unique.append(cell if seen[key] == 1 else f"{cell} ({seen[key]})")
        else:
            unique.append(cell)
    return unique


@dataclass(frozen=True)
class Layout:
    name: str  # e.g. "ICICI corporate statement"
    bank: str  # e.g. "ICICI"
    headers: tuple[str, ...]  # the file's header row, as shown (two-row headers joined)
    columns: dict[str, str] = field(default_factory=dict)  # role -> header text
    amount_style: str = "separate"
    balance_mode: str = "auto"  # resolved by the loader and stored when the layout is saved
    header_rows: int = 1
    invert_sign: bool = False  # signed style only: positive numbers are money out

    def problems(self) -> list[str]:
        out = []
        if self.amount_style not in AMOUNT_STYLES:
            out.append(f"Unknown amount style {self.amount_style!r}")
        if self.balance_mode not in BALANCE_MODES:
            out.append(f"Unknown balance mode {self.balance_mode!r}")
        unknown = sorted(set(self.columns) - set(ROLES))
        if unknown:
            out.append(f"Unknown column roles: {', '.join(unknown)}")
        needed = ("date", "description", *AMOUNT_STYLES.get(self.amount_style, ()))
        missing = [ROLES[r] for r in needed if r not in self.columns]
        if missing:
            out.append(f"Choose the column for: {', '.join(missing)}")
        headers = {norm(h) for h in self.headers}
        absent = [h for h in self.columns.values() if norm(h) not in headers]
        if absent:
            out.append(f"Columns not in the header row: {', '.join(absent)}")
        if len({norm(h) for h in self.columns.values()}) < len(self.columns):
            out.append("One column is chosen for two different fields")
        return out

    def to_json(self) -> dict:
        data = asdict(self)
        data["headers"] = list(self.headers)
        return data

    @classmethod
    def from_json(cls, data: dict) -> "Layout":
        return cls(
            name=str(data["name"]), bank=str(data["bank"]), headers=tuple(str(h) for h in data["headers"]),
            columns={str(k): str(v) for k, v in data["columns"].items()},
            amount_style=str(data.get("amount_style", "separate")),
            balance_mode=str(data.get("balance_mode", "auto")),
            header_rows=int(data.get("header_rows", 1)), invert_sign=bool(data.get("invert_sign", False)),
        )

    def with_(self, **changes) -> "Layout":
        return replace(self, **changes)


@dataclass(frozen=True)
class Located:
    sheet: GridSheet
    header_index: int  # 0-based row of the (first) header row
    headers: list[str]
    index: dict[str, int]  # role -> column number

    @property
    def first_data_row(self) -> int:
        return self.header_index + 1


def overlap(a: list[str] | tuple[str, ...], b: list[str] | tuple[str, ...]) -> float:
    left, right = {norm(x) for x in a if norm(x)}, {norm(x) for x in b if norm(x)}
    return len(left & right) / len(left | right) if left | right else 0.0


def locate(grid: RawGrid, layout: Layout) -> Located:
    """Find the layout's header row in the file. Raises ReadProblem naming the missing columns."""
    wanted = {role: norm(header) for role, header in layout.columns.items()}
    best: tuple[int, list[str]] | None = None
    for sheet in grid.sheets:
        for i in range(min(HEADER_SCAN_ROWS, len(sheet.rows))):
            cells = header_cells(sheet.rows, i, layout.header_rows)
            keys = [norm(c) for c in cells]
            found = sum(1 for w in wanted.values() if w in keys)
            if found == len(wanted):
                index = {role: keys.index(w) for role, w in wanted.items()}
                return Located(sheet, i + layout.header_rows - 1, cells, index)
            if best is None or found > best[0]:
                best = (found, keys)
    seen = set(best[1]) if best else set()
    missing = [layout.columns[r] for r, w in wanted.items() if w not in seen]
    raise ReadProblem(f"{grid.file_name}: not in the '{layout.name}' layout; columns not found: {', '.join(missing)}")


def recognise(grid: RawGrid, layouts: list[tuple[int, Layout]], minimum: float = 0.8) -> tuple[int, Layout] | None:
    """The saved layout this file is in: all its columns present and the header row (nearly) the same.
    Ties go to the newest layout."""
    best: tuple[float, int, Layout] | None = None
    for layout_id, layout in layouts:
        try:
            found = locate(grid, layout)
        except ReadProblem:
            continue
        score = overlap(layout.headers, found.headers)
        if score >= minimum and (best is None or (score, layout_id) > (best[0], best[1])):
            best = (score, layout_id, layout)
    return (best[1], best[2]) if best else None


HDFC_LAYOUT = Layout(
    name="HDFC corporate statement",
    bank="HDFC",
    headers=("Book Date", "Description", "Ledger Balance", "Credit", "Debit", "Value Date", "Reference No",
             "Transaction Branch"),
    columns={"date": "Book Date", "description": "Description", "balance": "Ledger Balance", "credit": "Credit",
             "debit": "Debit", "value_date": "Value Date", "reference": "Reference No",
             "branch": "Transaction Branch"},
    amount_style="separate",
    balance_mode="marker_rows",  # daily 'Opening Balance' rows, a final 'Closing Balance' and a 'Total' row
)
BUILTIN_LAYOUTS = {"hdfc": HDFC_LAYOUT}
