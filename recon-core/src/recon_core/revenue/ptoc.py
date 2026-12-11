"""SAP's PTOC report (Parent To Child IO): which Parent IO each child IO (SAP order) belongs to.

Finance downloads it every month, because new IOs are opened all the time. The file has a "Data" sheet
(Parent IO number, IO Description, Budgeted Amount, Child IO Number, business area, dates) and usually a
two-column pivot of it ("Child IO Number", "Parent IO number"). The Data sheet is preferred because it also
carries each Parent IO's description; the pivot is enough when it is the only sheet.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from recon_core.io.xlsx_reader import ReadProblem, read_table
from recon_core.sources.base import Problem

CHILD = ("Child IO Number", "Child IO number", "Child IO No", "Child IO")
PARENT = ("Parent IO number", "Parent IO Number", "Parent IO No", "Parent IO")
DESCRIPTION = ("IO Description", "Parent IO Description")
_IO = re.compile(r"^\d{6,12}$")


def clean_io(value) -> str:
    """An IO number as text ("8710020163.0" -> "8710020163"); anything that is not an IO number -> ""."""
    text = (str(value) if value is not None else "").strip()
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".")[0]
    return text if _IO.match(text) else ""


@dataclass
class Ptoc:
    file_name: str
    sha256: str
    sheet: str
    parents: dict[str, str]  # child IO -> Parent IO
    descriptions: dict[str, str] = field(default_factory=dict)  # Parent IO -> IO Description
    rows: int = 0
    problems: list[Problem] = field(default_factory=list)

    def summary(self) -> dict:
        return {"rows": self.rows, "month": None, "net_paise": 0, "duration_x100": 0, "sheet": self.sheet,
                "children": len(self.parents), "parents": len(set(self.parents.values())),
                "descriptions": len(self.descriptions)}


def _column(columns: list[str], names: tuple[str, ...]) -> str | None:
    stripped = {c.strip(): c for c in columns}
    return next((stripped[n] for n in names if n in stripped), None)


def load_ptoc(path: str | Path) -> Ptoc:
    """Read a PTOC export. Raises ReadProblem when no sheet has the child and parent IO columns."""
    try:  # the Data sheet: pairs plus descriptions
        raw = read_table(path, [CHILD, PARENT, DESCRIPTION])
    except ReadProblem:
        raw = read_table(path, [CHILD, PARENT])
    frame = raw.frame
    child_col, parent_col = _column(frame.columns, CHILD), _column(frame.columns, PARENT)
    desc_col = _column(frame.columns, DESCRIPTION)

    found: dict[str, set[str]] = {}
    descriptions: dict[str, str] = {}
    skipped = 0
    for rec in frame.iter_rows(named=True):
        child, parent = clean_io(rec.get(child_col)), clean_io(rec.get(parent_col))
        if not child or not parent:
            skipped += 1  # blanks, "Grand Total", headers repeated in the export
            continue
        found.setdefault(child, set()).add(parent)
        description = (rec.get(desc_col) or "").strip() if desc_col else ""
        if description and parent not in descriptions:
            descriptions[parent] = description
    if not found:
        raise ReadProblem(f"{raw.file_name}: no child IO / Parent IO pairs found")

    # SAP lists some child IOs under more than one Parent IO. Finance's pivot of the report shows the
    # smallest Parent IO number for those (checked on all 221 such children in the July 2026 file).
    parents = {child: min(options) for child, options in found.items()}
    several = sorted(child for child, options in found.items() if len(options) > 1)
    problems: list[Problem] = []
    if several:
        problems.append(Problem("warning", f"{len(several)} child IOs are listed under more than one Parent IO "
                                           f"(e.g. {', '.join(several[:5])}); the smallest Parent IO number is used, "
                                           "as in Finance's PTOC pivot"))
    return Ptoc(file_name=raw.file_name, sha256=raw.sha256, sheet=raw.sheet, parents=parents,
                descriptions=descriptions, rows=frame.height - skipped, problems=problems)
