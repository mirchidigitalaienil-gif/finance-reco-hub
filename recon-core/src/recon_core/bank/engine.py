"""Bank reconciliation: SAP bank GL lines vs bank statement lines.

Passes run strongest evidence first; each only sees lines still open, and a pair is accepted only
when both lines have exactly one candidate (ambiguous cases go to people, never guessed):

  L1  SAP document number appears in the bank narration              (Finance's first rule)
  L2  SAP reference (Assignment / Reference / cheque / header) = bank reference   (second rule)
  L2n SAP text = bank narration, same amount, close dates (e.g. salary rejections booked from the statement)
  P0  SAP reversal pairs (payment and its reversal, both inside SAP)
  P0b Bank reversal pairs (debit and its refund, both on the statement)
  L2t Reference match within the rounding tolerance or a few days late (flagged for review)
  L4  Groups: several lines on one side add up to one line on the other
  L3  Same amount within the date window
  L4t Batches: SAP lines of one date and document type (month-end salary) paid as 1-3 bank debits
      up to a few days later, often in the next month (the batch is carried forward until then)
  L3c A cheque the bank paid whose number SAP does not carry: same amount, issued within its validity
  P0s Stale cheque written back in SAP: the write-back cancels the original cheque payment
  L3b A bank line (this month's or carried) and the SAP entry Finance made for it days later: same
      amount, SAP up to the late window after the bank

Open lines on both sides are carried to the next month's run: a cheque presented one, two or three
months later still finds its SAP line, and a charge on the 30th finds the entry Finance makes next month. Whatever is left is classified (cheque not presented, stale cheque,
charge not booked, ...) and feeds the BRS.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date

from recon_core.bank.brs import summarize
from recon_core.bank.loaders import (BankStatement, GlData, bank_tokens, cheque_number, doc_numbers_in, gl_refs,
                                     ref_key)
from recon_core.bank.settings import BankSettings
from recon_core.normalize import rupees
from recon_core.sources.base import Problem

L1 = "L1 Document number"
L2 = "L2 Reference"
L2_PARTIAL = "L2 Reference (partial)"
L2_TEXT = "L2 Same narration"
P0 = "SAP reversal pair"
P0B = "Bank reversal pair"
L2T = "L2 Reference (rounding / late)"
L4_REF = "L4 Group by reference"
L4_TEXT = "L4 Group by date + text"
L3 = "L3 Amount + date"
L4_TYPE = "L4 Group by date + document type"
L3_CHEQUE = "L3 Cheque by amount"
P0_STALE = "Stale cheque written back"
L3_BOOKED_LATER = "L3 Bank line booked later"
MANUAL = "Manual"
LEVELS = (L1, L2, L2_PARTIAL, L2_TEXT, P0, P0B, L2T, L4_REF, L4_TEXT, L3, L4_TYPE, L3_CHEQUE, P0_STALE, L3_BOOKED_LATER, MANUAL)
CHEQUE_WORDS = ("CHQ", "CHEQUE")


def _days(a: str, b: str) -> int:
    if not a or not b:
        return 999
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def _bank_days(gl: dict, bank: dict) -> int:
    return min(_days(gl["date"], bank["date"]), _days(gl["date"], bank["value_date"]))


def _after(earlier: str, later: str) -> int | None:
    """Days from `earlier` to `later` (negative if later comes first); None without dates."""
    if not earlier or not later:
        return None
    return (date.fromisoformat(later) - date.fromisoformat(earlier)).days


def _words(line: dict) -> str:
    return " ".join(line.get(k) or "" for k in ("assignment", "reference", "header_text", "text")).upper()


def _norm_text(value: str | None) -> str:
    return " ".join((value or "").upper().split())


MIN_TEXT = 15  # shorter texts ("NEFT", "CHGS") say nothing about which line it is


def same_narration(sap_text: str, bank_text: str) -> bool:
    """SAP text copied from the bank narration: equal, or SAP's 50-character text is the narration's start."""
    if len(sap_text) < MIN_TEXT:
        return False
    return sap_text == bank_text or (len(sap_text) >= 40 and bank_text.startswith(sap_text))


def is_stale_write_back(line: dict) -> bool:
    return "STALE" in _words(line)


def is_cheque_line(bank: dict) -> bool:
    text = bank["description"].upper()
    return any(word in text for word in CHEQUE_WORDS)


def _follow_clearing(m: "_Matcher") -> bool:
    """SAP's clearing document decides: when SAP cleared a payment against its reversal (same clearing
    document, amounts cancel) but the payment alone was matched to a bank line and the reversal is left
    open, the two SAP lines cancel each other and the bank line is shown as paid by the bank although the
    SAP payment was reversed."""
    by_clearing: dict[str, list[dict]] = defaultdict(list)
    for g in m.gl:
        if g.get("clearing_doc"):
            by_clearing[g["clearing_doc"]].append(g)
    by_line = {lid: match for match in m.matches for lid in match["gl"] + match["bank"]}
    gl_by_id = {g["id"]: g for g in m.gl}
    changed = False
    for clearing, group in by_clearing.items():
        if len(group) != 2 or group[0]["amount"] + group[1]["amount"] != 0:
            continue
        open_ = [g for g in group if g["id"] not in m.used]
        if len(open_) != 1:
            continue
        reversal = open_[0]
        payment = next(g for g in group if g is not reversal)
        match = by_line.get(payment["id"])
        if match is None or match["gl"] != [payment["id"]] or len(match["bank"]) != 1:
            continue
        bank_line = next(b for b in m.bank if b["id"] == match["bank"][0])
        m.matches.remove(match)
        m.used.difference_update(match["gl"] + match["bank"])
        bank_line["sap_payment_reversed"] = clearing
        m.add(P0, [gl_by_id[payment["id"]], reversal], [],
              f"SAP cleared the payment against its reversal (clearing document {clearing}); no net SAP entry")
        changed = True
    return changed


def _knock_off_link(a: dict, b: dict) -> str | None:
    head_a, head_b = (a.get("header_text") or "").strip().upper(), (b.get("header_text") or "").strip().upper()
    if head_a and head_a == head_b and " " not in head_a and len(head_a) >= 6:
        return "its document header text"
    text_a = _norm_text(a.get("text"))
    if (len(text_a) >= 10 and text_a == _norm_text(b.get("text")) and a.get("offset_account")
            and a.get("offset_account") == b.get("offset_account") and abs(_after(a["date"], b["date"]) or 999) <= 31):
        return "the same text and offsetting account"
    return None


def _knock_off(m: "_Matcher") -> bool:
    """Pair SAP postings with their reversals; one candidate each way, preferring the same document type and
    date (a payment, its reversal and the real payment can share one reference). Returns True if any paired."""
    def candidates(a: dict, by_amount: dict) -> list[tuple[dict, str]]:
        found = [(b, how) for b in by_amount.get(-a["amount"], [])
                 if b["id"] != a["id"] and b["id"] not in m.used and (how := _knock_off_link(a, b))]
        if not found:
            return []
        closeness = lambda b: (b.get("doc_type") == a.get("doc_type")) + (b["date"] == a["date"])  # noqa: E731
        best = max(closeness(b) for b, _ in found)
        return [(b, how) for b, how in found if closeness(b) == best]

    paired = False
    while True:
        open_gl = [g for g in m.open_gl() if g["amount"]]
        by_amount = _index(open_gl, lambda g: [g["amount"]])
        progress = False
        for a in open_gl:
            if a["id"] in m.used or a["amount"] > 0:
                continue
            found = candidates(a, by_amount)
            if len(found) != 1:
                continue
            b, how = found[0]
            back = candidates(b, by_amount)
            if len(back) == 1 and back[0][0]["id"] == a["id"]:
                m.add(P0, [a, b], [], f"Posted and reversed inside SAP (knock-off, linked by {how}); no bank movement")
                if how.startswith("the same text"):
                    m.matches[-1]["flags"].append("linked by text only")
                progress = paired = True
        if not progress:
            return paired


def _unique_subset(lines: list[dict], total: int, max_size: int = 3) -> list[dict] | None:
    """The one combination of 1..max_size lines adding up to `total` (smallest size first); None if
    there is none or more than one at that size."""
    by_amount: dict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        by_amount[line["amount"]].append(i)
    singles = by_amount.get(total, [])
    if singles:
        return [lines[singles[0]]] if len(singles) == 1 else None
    for size in range(2, max_size + 1):
        found: list[tuple[int, ...]] = []
        if size == 2:
            for i, a in enumerate(lines):
                found += [(i, j) for j in by_amount.get(total - a["amount"], []) if j > i]
                if len(found) > 1:
                    return None
        else:
            for i in range(len(lines)):
                for j in range(i + 1, len(lines)):
                    rest = total - lines[i]["amount"] - lines[j]["amount"]
                    found += [(i, j, k) for k in by_amount.get(rest, []) if k > j]
                    if len(found) > 1:
                        return None
        if found:
            return [lines[i] for i in found[0]]
    return None


@dataclass
class BankResult:
    month: str
    settings: BankSettings
    gl: GlData
    bank: BankStatement
    lines: list[dict]  # every SAP and bank line with match_id / level / category / proposed_entry
    matches: list[dict]
    summary: dict
    problems: list[Problem] = field(default_factory=list)

    @property
    def controls_ok(self) -> bool:
        return all(c["ok"] for c in self.summary["controls"])


class _Matcher:
    def __init__(self, gl: list[dict], bank: list[dict], settings: BankSettings):
        self.gl, self.bank, self.s = gl, bank, settings
        self.matches: list[dict] = []
        self.used: set[str] = set()

    def open_gl(self) -> list[dict]:
        return [l for l in self.gl if l["id"] not in self.used]

    def open_bank(self) -> list[dict]:
        return [l for l in self.bank if l["id"] not in self.used]

    def add(self, level: str, gl: list[dict], bank: list[dict], reason: str) -> None:
        gl_sum = sum(l["amount"] for l in gl)
        bank_sum = sum(l["amount"] for l in bank)
        flags = []
        if gl and bank and gl_sum != bank_sum:
            flags.append(f"rounding Rs {rupees(gl_sum - bank_sum)}")
        if gl and bank:
            gap = max(_bank_days(g, b) for g in gl for b in bank)
            if gap > self.s.date_window_days:
                flags.append(f"{gap} days apart")
        match = {"id": max((x["id"] for x in self.matches), default=0) + 1, "level": level, "reason": reason,
                 "gl": [l["id"] for l in gl], "bank": [l["id"] for l in bank],
                 "gl_amount": gl_sum, "bank_amount": bank_sum, "diff": gl_sum - bank_sum, "flags": flags}
        self.matches.append(match)
        for line in gl + bank:
            self.used.add(line["id"])

    def one_to_one(self, level: str, candidates: Callable[[dict], Iterable[tuple[dict, str]]]) -> None:
        """Pair SAP and bank lines where each has exactly one open candidate; repeat until stable."""
        while True:
            by_gl: dict[str, list[tuple[dict, str]]] = {}
            by_bank: dict[str, set[str]] = defaultdict(set)
            for g in self.open_gl():
                found = [(b, why) for b, why in candidates(g) if b["id"] not in self.used]
                unique = {b["id"]: (b, why) for b, why in found}
                if unique:
                    by_gl[g["id"]] = list(unique.values())
                    for b_id in unique:
                        by_bank[b_id].add(g["id"])
            progress = False
            gl_by_id = {l["id"]: l for l in self.gl}
            for g_id, found in by_gl.items():
                if len(found) == 1 and len(by_bank[found[0][0]["id"]]) == 1:
                    b, why = found[0]
                    if g_id not in self.used and b["id"] not in self.used:
                        self.add(level, [gl_by_id[g_id]], [b], why)
                        progress = True
            if not progress:
                return


def _index(lines: list[dict], keys: Callable[[dict], Iterable[str]]) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = defaultdict(list)
    for line in lines:
        for key in keys(line):
            index[key].append(line)
    return index


def _match(gl: list[dict], bank: list[dict], s: BankSettings) -> list[dict]:
    m = _Matcher(gl, bank, s)
    by_doc = _index(bank, lambda b: b["doc_numbers"])
    by_token = _index(bank, lambda b: b["tokens"])

    # L1: SAP document number in the narration, same amount.
    m.one_to_one(L1, lambda g: [(b, f"SAP document {g['doc_no']} appears in the bank narration")
                                for b in by_doc.get(g["doc_no"], []) if b["amount"] == g["amount"]])

    # L2: a SAP reference equals a bank reference, same amount.
    m.one_to_one(L2, lambda g: [(b, f"Reference {r} on both sides")
                                for r in g["refs"] for b in by_token.get(r, []) if b["amount"] == g["amount"]])

    # L2 partial: a long SAP reference sits inside the bank reference or narration.
    def partial(g):
        for b in m.open_bank():
            if b["amount"] != g["amount"]:
                continue
            text = (b["reference"] + " " + b["description"]).upper()
            for r in g["refs"]:
                if len(r) >= 8 and r in text:
                    yield b, f"Reference {r} found inside the bank line"
                    break
    m.one_to_one(L2_PARTIAL, partial)

    # L2 same narration: SAP's text is the bank narration (an entry booked from the statement, e.g. a
    # rejected salary credit "REV: <account> TO <account>"), same amount, within the date window.
    bank_by_amount = _index(bank, lambda b: [b["amount"]])
    m.one_to_one(L2_TEXT, lambda g: [
        (b, "Same narration on both sides") for b in bank_by_amount.get(g["amount"], [])
        if same_narration(_norm_text(g.get("text")), _norm_text(b["description"]))
        and _bank_days(g, b) <= s.date_window_days])

    # P0: SAP payment and its reversal (opposite amounts, linked by assignment, document or clearing doc).
    open_gl = m.open_gl()
    for i, a in enumerate(open_gl):
        if a["id"] in m.used or a["amount"] == 0:
            continue
        for b in open_gl[i + 1:]:
            if b["id"] in m.used or a["amount"] + b["amount"] != 0:
                continue
            same_assignment = a["assignment"] and a["assignment"] == b["assignment"] and " " not in a["assignment"]
            linked = (a["assignment"] == b["doc_no"] or b["assignment"] == a["doc_no"]
                      or (a["clearing_doc"] and a["clearing_doc"] in (b["doc_no"], b["clearing_doc"]))
                      or (b["clearing_doc"] and b["clearing_doc"] == a["doc_no"]))
            if same_assignment or linked:
                m.add(P0, [a, b], [], "Posted and reversed inside SAP; no bank movement")
                break

    # P0 knock-off: a posting and its reversal where Assignment holds a name and there is no clearing
    # document. Linked by Document Header Text (a reference such as the UTR), else by the same text and
    # offsetting account within a month. A payment left alone by its knocked-off twin then finds its bank line.
    if _knock_off(m):
        m.one_to_one(L2_PARTIAL, partial)

    # P0b: bank debit and its refund (opposite amounts, a shared reference, within a few days).
    open_bank = m.open_bank()
    for i, a in enumerate(open_bank):
        if a["id"] in m.used or a["amount"] == 0:
            continue
        for b in open_bank[i + 1:]:
            if (b["id"] not in m.used and a["amount"] + b["amount"] == 0
                    and _days(a["date"], b["date"]) <= s.reversal_window_days
                    and set(a["tokens"]) & set(b["tokens"])):
                m.add(P0B, [], [a, b], "Debited and refunded by the bank; nets to zero")
                break

    # L2t: reference match where the amount is within tolerance or the dates are a few days apart. When a
    # reference repeats (a payment, its refund and the payment again), a same-day candidate wins.
    def late_or_rounded(g):
        found = [(b, f"Reference {r} on both sides; amount differs by Rs {rupees(g['amount'] - b['amount'])}"
                     if g["amount"] != b["amount"] else f"Reference {r} on both sides")
                 for r in g["refs"] for b in by_token.get(r, [])
                 if b["id"] not in m.used and abs(g["amount"] - b["amount"]) <= s.tolerance_paise
                 and _bank_days(g, b) <= s.late_window_days]
        same_day = [c for c in found if _bank_days(g, c[0]) == 0]
        return same_day if same_day and len({c[0]["id"] for c in found}) > 1 else found
    m.one_to_one(L2T, late_or_rounded)

    # L4 by reference: several bank lines with one SAP line's reference (GST 18 = 9 + 9), or the reverse.
    for g in m.open_gl():
        for r in g["refs"]:
            group = [b for b in by_token.get(r, []) if b["id"] not in m.used]
            if len(group) >= 2 and abs(sum(b["amount"] for b in group) - g["amount"]) <= s.tolerance_paise:
                m.add(L4_REF, [g], group, f"{len(group)} bank lines with reference {r} add up to one SAP line")
                break
    gl_by_ref = _index(m.open_gl(), lambda g: g["refs"])
    for b in m.open_bank():
        for t in b["tokens"]:
            group = [g for g in gl_by_ref.get(t, []) if g["id"] not in m.used]
            if len(group) >= 2 and abs(sum(g["amount"] for g in group) - b["amount"]) <= s.tolerance_paise:
                m.add(L4_REF, group, [b], f"{len(group)} SAP lines with reference {t} add up to one bank line")
                break

    # L4 by date + text: e.g. 197 salary lines posted together = one bulk transfer.
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for g in m.open_gl():
        if g["text"]:
            groups[(g["date"], g["text"])].append(g)
    for (day, text), group in sorted(groups.items()):
        if len(group) < 2:
            continue
        total = sum(g["amount"] for g in group)
        found = [b for b in m.open_bank() if b["amount"] == total
                 and min(_days(day, b["date"]), _days(day, b["value_date"])) <= s.date_window_days]
        if len(found) == 1:
            m.add(L4_TEXT, group, found, f"{len(group)} SAP lines '{text[:40]}' on {day} add up to one bank line")

    # L3: same amount within the date window, one candidate each way.
    m.one_to_one(L3, lambda g: [(b, f"Same amount, {_bank_days(g, b)} day(s) apart")
                                for b in m.open_bank()
                                if b["amount"] == g["amount"] and _bank_days(g, b) <= s.date_window_days])

    # L4 by date + document type: a batch posted on one date (salary on the last day of the month, lines
    # with different texts) paid as 1-3 bulk debits up to group_window_days later, often next month.
    batches: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for g in m.open_gl():
        if g["date"] and g["doc_type"]:
            batches[(g["date"], g["doc_type"], g["gl_account"])].append(g)
    for (day, doc_type, _account), group in sorted(batches.items()):
        total = sum(g["amount"] for g in group)
        if len(group) < 2 or total == 0:
            continue
        candidates = [b for b in m.open_bank() if b["date"] and (b["amount"] < 0) == (total < 0)
                      and -s.date_window_days <= _after(day, b["date"]) <= s.group_window_days]
        found = _unique_subset(candidates, total, min(3, len(group) - 1))  # fewer bank lines: a real bulk payment
        if found:
            m.add(L4_TYPE, group, found, f"{len(group)} SAP lines ({doc_type}) posted on {day} add up to "
                                         f"{len(found)} bank line{'s' if len(found) > 1 else ''}")

    # L3 cheque: the bank paid a cheque, SAP has the payment but not that cheque number. Same amount,
    # SAP dated up to the cheque's validity (plus the late window) before the bank, one candidate each way.
    window = s.cheque_valid_days + s.late_window_days
    cheques = [b for b in bank if is_cheque_line(b)]

    def cheque_candidates(g):
        own = cheque_number(g)
        for b in cheques:
            age = _after(g["date"], b["date"])
            if (b["id"] not in m.used and b["amount"] == g["amount"] and age is not None and 0 <= age <= window
                    and (not own or own == ref_key(b["reference"]))):
                yield b, f"Cheque paid by the bank {age} day(s) after the SAP payment, same amount"
    first = len(m.matches)
    m.one_to_one(L3_CHEQUE, cheque_candidates)
    for match in m.matches[first:]:
        match["flags"].append("matched on amount only")

    # Stale cheques: SAP's write-back ("STALE", text such as "CHQ#54793#4060001252") cancels the original
    # payment, found by its document number, else its cheque number, else a single same-amount payment.
    for w in [g for g in m.open_gl() if g["amount"] > 0 and is_stale_write_back(g)]:
        if w["id"] in m.used:
            continue
        words = _words(w)
        docs = set(re.findall(r"(?<!\d)\d{10}(?!\d)", words)) - {w["doc_no"]}
        numbers = {ref_key(n) for n in re.findall(r"CHQ\D{0,3}(\d{4,8})", words)}
        originals = [g for g in m.open_gl() if g["amount"] == -w["amount"] and g["id"] != w["id"]
                     and not is_stale_write_back(g) and (_after(g["date"], w["date"]) or 0) >= 0]
        for how, pick in (("its document number", lambda g: g["doc_no"] in docs),
                          ("its cheque number", lambda g: cheque_number(g) in numbers),
                          ("amount only", lambda g: True)):
            found = [g for g in originals if pick(g)]
            if len(found) == 1:
                m.add(P0_STALE, [found[0], w], [], f"Stale cheque written back in SAP; original payment found by {how}")
                if how == "amount only":
                    m.matches[-1]["flags"].append("matched on amount only")
                break

    # Bank first, SAP later: the bank paid (or received) and Finance booked it in SAP days afterwards, in
    # the same month or the next (e.g. an NSE fee paid on the 14th, booked on the 21st; a charge on the
    # 30th booked next month). Same amount, SAP up to the late window after, one candidate each way.
    def booked_later(g):
        if g.get("prior"):
            return
        for b in m.open_bank():
            age = _after(b["date"], g["date"])
            if b["amount"] == g["amount"] and age is not None and 0 <= age <= s.late_window_days:
                yield b, f"Bank line of {b['date']} booked in SAP {age} day(s) later, same amount"
    first = len(m.matches)
    m.one_to_one(L3_BOOKED_LATER, booked_later)
    for match in m.matches[first:]:
        match["flags"].append("matched on amount only")

    if _follow_clearing(m):  # a bank line freed this way may belong to the payment SAP booked again
        m.one_to_one(L2, lambda g: [(b, f"Reference {r} on both sides")
                                    for r in g["refs"] for b in by_token.get(r, []) if b["amount"] == g["amount"]])
        m.one_to_one(L2T, late_or_rounded)
        m.one_to_one(L3, lambda g: [(b, f"Same amount, {_bank_days(g, b)} day(s) apart")
                                    for b in m.open_bank()
                                    if b["amount"] == g["amount"] and _bank_days(g, b) <= s.date_window_days])
    return m.matches


STALE_CHEQUE = "Cheque older than 3 months, not presented (stale)"
OPEN_CHEQUE = "Cheque issued, not yet presented"


def classify_gl(line: dict, s: BankSettings, as_of: str = "") -> tuple[str, str]:
    words = _words(line)
    if "STALE" in words:
        return "Stale cheque written back in SAP (no bank movement)", ""
    if abs(line["amount"]) <= s.tolerance_paise and ("ROUND" in words or "DIFF" in words):
        return "Rounding write-off in SAP", ""
    if cheque_number(line) and line["amount"] < 0:
        age = _after(line["date"], as_of)
        if age is not None and age > s.cheque_valid_days:
            return STALE_CHEQUE, "Write the cheque back in SAP (Dr Bank / Cr vendor) and reissue if still owed"
        return OPEN_CHEQUE, ""
    if line.get("prior"):
        return "Earlier month's open item, still not in the bank", ""
    if line["amount"] < 0:
        return "Payment in SAP, not yet debited by the bank", ""
    return "Receipt in SAP, not yet credited by the bank", ""


def classify_bank(line: dict, s: BankSettings) -> tuple[str, str]:
    if line.get("sap_payment_reversed"):
        return ("Paid by the bank, but the SAP payment was reversed",
                f"Re-book the payment in SAP (it was cleared against its reversal, clearing document "
                f"{line['sap_payment_reversed']}), or recover the amount from the bank")
    text = line["description"].upper()
    for p in s.patterns:
        if any(word.upper() in text for word in p.contains):
            return p.category, p.proposed_entry
    if line.get("prior"):
        return "Earlier month's bank line, still not booked in SAP", "Book it in SAP (identify the party or charge)"
    if line["amount"] > 0:
        return ("Receipt in bank, not booked in SAP",
                "Book it in SAP: a returned payment or refund reverses the payment (Dr Bank / Cr vendor); "
                "a customer receipt is Dr Bank / Cr customer")
    return "Debit in bank, not booked in SAP", "Dr expense or vendor (identify) / Cr Bank"


def apply_matches(lines: list[dict], matches: list[dict], s: BankSettings) -> None:
    """Write match_id/level onto lines and classify the open ones (also used after manual changes)."""
    by_line = {lid: m for m in matches for lid in m["gl"] + m["bank"]}
    as_of = max((l["date"] for l in lines if l.get("date")), default="")  # ages are counted to the month's last line
    for line in lines:
        m = by_line.get(line["id"])
        if m:
            line.update(match_id=m["id"], level=m["level"], category="Matched", proposed_entry="")
            if (line.get("set_aside") or {}).get("rule"):
                line.pop("set_aside")
            continue
        category, entry = classify_gl(line, s, as_of) if line["side"] == "sap" else classify_bank(line, s)
        line.update(match_id=None, level=None, category=category, proposed_entry=entry)
        _set_aside(line, s)


SET_ASIDE = "Set aside"


def _set_aside(line: dict, s: BankSettings) -> None:
    """An open line Finance does not want in the reconciliation: set aside by hand (kept as it is) or by a
    rule (worked out again every time, so changing the rules changes the result). `keep` overrides rules."""
    current = line.get("set_aside")
    if current and current.get("rule"):
        line.pop("set_aside")
        current = None
    if not current and not line.get("keep"):
        rule = next((r for r in s.set_aside_rules if r.applies(line)), None)
        if rule:
            current = line["set_aside"] = {"rule": rule.name, "reason": f"Rule: {rule.name}"}
    if current:
        line["why_open"] = line["category"]
        line.update(category=f"{SET_ASIDE}: {current['reason']}", proposed_entry="")


def reconcile_bank(
    gl: GlData,
    bank: BankStatement,
    settings: BankSettings | None = None,
    prior_open_items: list[dict] | None = None,
    sap_opening_paise: int | None = None,
    prior_bank_items: list[dict] | None = None,
    check_month: bool = True,
) -> BankResult:
    """Run the bank reco. `prior_open_items` / `prior_bank_items` are the earlier run's unmatched SAP and bank
    lines (carried forward); carried bank lines are not part of this month's statement movement."""
    s = settings or BankSettings()
    problems = list(gl.problems) + list(bank.problems)
    if check_month and gl.month and bank.month and gl.month != bank.month:
        problems.append(Problem("error", f"Month mismatch: SAP is {gl.month}, bank statement is {bank.month}"))

    def carried_id(item, i, prefix):  # register items keep one id in every run: R<register id>
        return f"R{item['register_id']}" if item.get("register_id") else f"{prefix}{i + 1}"

    prior = [dict(item, prior=True, id=carried_id(item, i, "P")) for i, item in enumerate(prior_open_items or [])]
    for item in prior:  # rebuilt with today's rules (runs made earlier kept cheque numbers' leading zeros)
        item["refs"] = gl_refs(item)
    gl_lines = prior + [dict(l) for l in gl.lines]
    prior_bank = [dict(item, prior=True, id=carried_id(item, i, "PB")) for i, item in enumerate(prior_bank_items or [])]
    for item in prior_bank:  # rebuilt with today's rules, like the SAP side
        item["tokens"] = bank_tokens(item.get("description") or "", item.get("reference") or "")
        item["doc_numbers"] = doc_numbers_in(item.get("description") or "")
    bank_lines = prior_bank + [dict(l) for l in bank.lines]
    matches = _match(gl_lines, bank_lines, s)
    lines = gl_lines + bank_lines
    apply_matches(lines, matches, s)
    summary = summarize(lines, matches, bank_opening=bank.opening_paise, bank_closing=bank.closing_paise,
                        sap_opening=sap_opening_paise, gl_totals_row=gl.totals_row_paise)
    return BankResult(gl.month, s, gl, bank, lines, matches, summary, problems)
