"""Weekly bank reco: several files in one run, and the same entry recognised across uploads.

Each weekly upload should hold only its own week. A line is recognised by what it says (its content key),
not by the file it came from, so a week's file that repeats an earlier day can be checked against what
the Hub already has: the same lines are duplicates, anything else is a mismatch.
"""

from collections import Counter
from dataclasses import replace

from recon_core.bank.loaders import BankStatement, GlData
from recon_core.normalize import rupees
from recon_core.sources.base import Problem


def _norm(value) -> str:
    return " ".join(str(value or "").upper().split())


def content_key(line: dict) -> str:
    """What makes an entry the same entry in another file (row numbers and file names do not count)."""
    if line["side"] == "sap":
        parts = (line.get("doc_no"), line.get("gl_account"), line["amount"], line.get("posting_date"),
                 line.get("entry_date") or line["date"], line.get("assignment"), line.get("text"))
    else:
        parts = (line["date"], line.get("value_date"), line["amount"], line.get("description"), line.get("reference"))
    return "|".join(_norm(p) for p in parts)


def keyed(lines: list[dict]) -> dict[str, dict]:
    """Lines by content key; identical lines in one file (two equal charges) get #1, #2 ..."""
    seen: Counter = Counter()
    out = {}
    for line in lines:
        key = content_key(line)
        seen[key] += 1
        out[f"{key}#{seen[key]}"] = line
    return out


def describe(line: dict) -> str:
    if line["side"] == "sap":
        what = " · ".join(x for x in (line.get("doc_no"), line.get("assignment"), line.get("text")) if x)
    else:
        what = " · ".join(x for x in (line.get("reference"), line.get("description")) if x)
    return f"{line['date']} Rs {rupees(line['amount'])} {what}".strip()


def combine_gl(parts: list[GlData]) -> GlData:
    """One SAP side from several exports, in upload order; each line keeps its file's hash (`sha`)."""
    if len(parts) == 1:
        gl = parts[0]
        return replace(gl, lines=[dict(l, sha=gl.sha256) for l in gl.lines])
    lines, problems, totals = [], [], 0
    for gl in parts:
        problems += gl.problems
        totals = None if totals is None or gl.totals_row_paise is None else totals + gl.totals_row_paise
        for l in gl.lines:
            lines.append(dict(l, id=f"G{len(lines) + 1}", sha=gl.sha256))
    month = max((gl.month for gl in parts if gl.month), default="")
    return GlData(" + ".join(gl.file_name for gl in parts), parts[-1].sha256, lines, totals, month, problems)


def combine_statements(parts: list[BankStatement]) -> BankStatement:
    """One statement from several consecutive ones: opening of the first, closing of the last."""
    if len(parts) == 1:
        st = parts[0]
        return replace(st, lines=[dict(l, sha=st.sha256) for l in st.lines])
    lines, problems = [], []
    for i, st in enumerate(parts):
        problems += st.problems
        if i and parts[i - 1].closing_paise != st.opening_paise:
            problems.append(Problem("warning", f"{st.file_name} opens at Rs {rupees(st.opening_paise)} but "
                                               f"{parts[i - 1].file_name} closed at Rs {rupees(parts[i - 1].closing_paise)}"))
        for l in st.lines:
            lines.append(dict(l, id=f"B{len(lines) + 1}", sha=st.sha256))
    last = parts[-1]
    month = max((st.month for st in parts if st.month), default="")
    return BankStatement(" + ".join(st.file_name for st in parts), last.sha256, last.bank, lines,
                         parts[0].opening_paise, last.closing_paise, month, problems, last.layout)


def without(gl: GlData, st: BankStatement, drop: set[int]) -> tuple[GlData, BankStatement]:
    """The files minus lines already reconciled in earlier weeks (by object id); ids are renumbered."""
    g = [l for l in gl.lines if id(l) not in drop]
    b = [l for l in st.lines if id(l) not in drop]
    for i, l in enumerate(g):
        l["id"] = f"G{i + 1}"
    for i, l in enumerate(b):
        l["id"] = f"B{i + 1}"
    # Repeated lines are the earliest days of the file, so the new lines start after them.
    skipped_bank = sum(l["amount"] for l in st.lines if id(l) in drop)
    skipped_gl = sum(l["amount"] for l in gl.lines if id(l) in drop)
    totals = None if gl.totals_row_paise is None else gl.totals_row_paise - skipped_gl
    return (replace(gl, lines=g, totals_row_paise=totals),
            replace(st, lines=b, opening_paise=st.opening_paise + skipped_bank))
