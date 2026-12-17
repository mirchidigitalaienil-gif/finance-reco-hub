"""Bank Reconciliation Statement and control checks, computed from lines and matches.

Works on plain dicts so the API can recompute it after manual matching.

    Balance as per SAP books
      = balance as per bank
      + SAP lines not yet in the bank          (cheques issued not presented, deposits in transit)
      - bank lines not yet in SAP              (charges, interest, receipts not booked)
      + differences inside matched pairs       (SAP rounded to the rupee, etc.)

The open items of earlier months (the register) enter as "brought forward" on both sides, so each
month's own open lines can be shown apart from older ones and the statement still ties.
"""

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date

AGE_BUCKETS = ((30, "0-30 days"), (60, "31-60 days"), (90, "61-90 days"), (None, "over 90 days"))


def month_end(month: str) -> str:
    """Last day of a YYYY-MM month, the date ages are counted to."""
    year, mon = int(month[:4]), int(month[5:7])
    return f"{month}-{monthrange(year, mon)[1]:02d}"


def age_bucket(line_date: str, as_of: str) -> str:
    if not line_date or not as_of:
        return AGE_BUCKETS[-1][1]
    days = (date.fromisoformat(as_of) - date.fromisoformat(line_date)).days
    return next(label for limit, label in AGE_BUCKETS if limit is None or days <= limit)


def _sum(lines) -> int:
    return sum(l["amount"] for l in lines)


def summarize(
    lines: list[dict],
    matches: list[dict],
    bank_opening: int,
    bank_closing: int,
    sap_opening: int | None = None,
    gl_totals_row: int | None = None,
    brought_forward: list[dict] | None = None,
    as_of: str = "",
    earlier_match_differences: int = 0,
) -> dict:
    """`brought_forward`: earlier months' items still open at this month's end (side, date, amount,
    category, origin_month); they are reconciling items in this BRS but not lines of this run."""
    bf = brought_forward or []
    bf_sap = [i for i in bf if i["side"] == "sap"]
    bf_bank = [i for i in bf if i["side"] == "bank"]
    gl = [l for l in lines if l["side"] == "sap"]
    bank = [l for l in lines if l["side"] == "bank"]
    this_month_gl = [l for l in gl if not l.get("prior")]
    this_month_bank = [l for l in bank if not l.get("prior")]  # carried bank lines are in earlier statements
    # Set aside by Finance (by hand or by a rule): out of the reconciliation and its BRS completely.
    aside_gl = [l for l in gl if not l.get("match_id") and l.get("set_aside")]
    aside_bank = [l for l in bank if not l.get("match_id") and l.get("set_aside")]
    open_gl = [l for l in gl if not l.get("match_id") and not l.get("set_aside")]
    open_bank = [l for l in bank if not l.get("match_id") and not l.get("set_aside")]
    match_diff = sum(m["diff"] for m in matches)

    gl_movement = _sum(this_month_gl)
    bank_movement = _sum(this_month_bank)
    # Rounding inside matched pairs stays in the SAP balance for good, so earlier months' count too.
    books_per_reconciliation = (bank_closing + _sum(open_gl) + _sum(bf_sap) - _sum(open_bank) - _sum(bf_bank)
                                + match_diff + earlier_match_differences)
    implied_opening = books_per_reconciliation - gl_movement
    books = (sap_opening + gl_movement) if sap_opening is not None else None

    def by_category(items):
        groups: dict[str, list] = defaultdict(list)
        for l in items:
            groups[l["category"]].append(l)
        return [{"category": c, "lines": len(v), "amount": _sum(v)} for c, v in sorted(groups.items())]

    def brought(items):
        ages: dict[str, list] = defaultdict(list)
        months: dict[str, list] = defaultdict(list)
        for i in items:
            ages[age_bucket(i["date"], as_of)].append(i)
            months[i["origin_month"]].append(i)
        return {"lines": len(items), "amount": _sum(items), "by_category": by_category(items),
                "by_age": [{"age": label, "lines": len(ages[label]), "amount": _sum(ages[label])}
                           for _, label in AGE_BUCKETS if ages[label]],
                "by_month": [{"month": m, "lines": len(v), "amount": _sum(v)} for m, v in sorted(months.items())]}

    levels = Counter()
    level_lines = Counter()
    level_amount = Counter()
    for m in matches:
        levels[m["level"]] += 1
        level_lines[m["level"]] += len(m["gl"]) + len(m["bank"])
        level_amount[m["level"]] += m["gl_amount"] if m["gl"] else m["bank_amount"]

    matched_ids = [lid for m in matches for lid in m["gl"] + m["bank"]]
    controls = [
        {"name": "Every line is in exactly one match or open", "expected": len(set(matched_ids)),
         "actual": len(matched_ids)},
        {"name": "Lines marked matched = lines inside matches", "expected": len(matched_ids),
         "actual": sum(1 for l in lines if l.get("match_id"))},
        {"name": "Bank: opening + movement = closing", "expected": bank_closing,
         "actual": bank_opening + bank_movement},
        {"name": "SAP + bank lines = matched + open + set aside (amount)", "expected": _sum(gl) + _sum(bank),
         "actual": sum(m["gl_amount"] + m["bank_amount"] for m in matches) + _sum(open_gl) + _sum(open_bank)
                   + _sum(aside_gl) + _sum(aside_bank)},
    ]
    if gl_totals_row is not None:
        controls.append({"name": "SAP export totals row = sum of lines", "expected": gl_totals_row,
                         "actual": gl_movement})
    if books is not None:
        controls.append({"name": "BRS: SAP balance = bank balance + reconciling items", "expected": books,
                         "actual": books_per_reconciliation})
    for c in controls:
        c["ok"] = c["expected"] == c["actual"]

    flagged = [m for m in matches if m["flags"]]
    return {
        "counts": {
            "sap_lines": len(this_month_gl), "prior_items": len(gl) - len(this_month_gl),
            "bank_lines": len(this_month_bank), "prior_bank_items": len(bank) - len(this_month_bank),
            "sap_matched": sum(1 for l in this_month_gl if l.get("match_id")),
            "bank_matched": sum(1 for l in this_month_bank if l.get("match_id")),
            "sap_open": len(open_gl), "bank_open": len(open_bank), "matches": len(matches), "flagged": len(flagged),
            "bf_sap": len(bf_sap), "bf_bank": len(bf_bank),
            "set_aside_sap": len(aside_gl), "set_aside_bank": len(aside_bank),
        },
        "levels": [{"level": k, "matches": v, "lines": level_lines[k], "amount": level_amount[k]}
                   for k, v in levels.items()],
        "brs": {
            "bank_opening": bank_opening, "bank_movement": bank_movement, "bank_closing": bank_closing,
            "sap_movement": gl_movement, "sap_opening": sap_opening, "sap_closing": books,
            "implied_sap_opening": implied_opening, "implied_sap_closing": books_per_reconciliation,
            "open_sap": by_category(open_gl), "open_sap_total": _sum(open_gl),
            "open_bank": by_category(open_bank), "open_bank_total": _sum(open_bank),
            "match_differences": match_diff,
            "earlier_match_differences": earlier_match_differences,
            "set_aside": {"sap": {"lines": len(aside_gl), "amount": _sum(aside_gl)},
                          "bank": {"lines": len(aside_bank), "amount": _sum(aside_bank)}},
            "brought_forward": {"sap": brought(bf_sap), "bank": brought(bf_bank), "as_of": as_of},
            "difference": None if books is None else books - books_per_reconciliation,
        },
        "controls": controls,
    }
