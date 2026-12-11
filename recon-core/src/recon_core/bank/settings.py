"""Bank reco settings Finance can change (stored as versioned JSON by the app)."""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Pattern:
    """Classifies a bank line that has no SAP entry, e.g. charges or interest."""

    name: str
    contains: tuple[str, ...]  # any of these words in the narration (case-insensitive)
    category: str
    proposed_entry: str


DEFAULT_PATTERNS: tuple[Pattern, ...] = (
    Pattern("Bank charges / GST on charges", ("CHGS", "CHG", "CHARGES", "CGST", "SGST", "IGST", "COMM ON"),
            "Bank charge not booked in SAP", "Dr Bank charges (and GST input credit) / Cr Bank"),
    Pattern("Interest", ("INT.CR", "INT CR", "INTEREST"),
            "Interest not booked in SAP", "Dr Bank / Cr Interest income"),
    Pattern("Cheque paid", ("CHQ PAID", "CHEQUE PAID"),
            "Cheque cleared by bank, not in this month's SAP lines (issued earlier?)",
            "None if it is an earlier month's open cheque; otherwise book the payment"),
    Pattern("Sweep", ("EOD SWEEP", "SWEEP"),
            "Sweep not booked in SAP", "Dr/Cr Bank / main pooling account"),
    Pattern("Return / refund", ("RETURN", "REFUND", "REVERSAL", "REV:", "REJECT"),
            "Return or refund not booked in SAP", "Reverse the original SAP payment or book the refund"),
)


SET_ASIDE_FIELDS = ("date_before", "gl_account", "doc_type", "category", "amount_at_most")


@dataclass(frozen=True)
class SetAsideRule:
    """Takes open lines out of the reconciliation (and its BRS) automatically, e.g. the 31 March cut-over
    entries or stale cheque write-backs Finance does not want to carry. Audited like every setting."""

    name: str
    field: str  # one of SET_ASIDE_FIELDS
    value: str  # date_before: YYYY-MM-DD · category: words it contains · amount_at_most: rupees
    side: str = "both"  # sap | bank | both
    enabled: bool = True

    def applies(self, line: dict) -> bool:
        if not self.enabled or (self.side != "both" and line["side"] != self.side):
            return False
        value = self.value.strip()
        if self.field == "date_before":
            return bool(line.get("date")) and line["date"] < value
        if self.field == "gl_account":
            return (line.get("gl_account") or "") == value
        if self.field == "doc_type":
            return (line.get("doc_type") or "").upper() == value.upper()
        if self.field == "category":
            return value.upper() in (line.get("category") or "").upper()
        if self.field == "amount_at_most":
            return abs(line["amount"]) <= round(float(value) * 100)
        return False


@dataclass(frozen=True)
class BankSettings:
    tolerance_paise: int = 100  # reference matches may differ by up to Rs 1 (SAP often rounds to the rupee)
    date_window_days: int = 3  # amount + date matching
    late_window_days: int = 7  # reference matches may be this many days apart
    reversal_window_days: int = 5  # bank debit and its refund
    group_window_days: int = 10  # a batch posted on one date (month-end salary) may be paid up to this many days later
    cheque_valid_days: int = 90  # RBI: a cheque is valid for 3 months; older unpresented cheques are stale
    patterns: tuple[Pattern, ...] = field(default=DEFAULT_PATTERNS)
    set_aside_rules: tuple[SetAsideRule, ...] = ()

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "BankSettings":
        patterns = tuple(Pattern(p["name"], tuple(p["contains"]), p["category"], p["proposed_entry"])
                         for p in data.get("patterns", []))
        values = {k: int(data[k]) for k in ("tolerance_paise", "date_window_days", "late_window_days",
                                             "reversal_window_days", "group_window_days", "cheque_valid_days") if k in data}
        rules = []
        for r in data.get("set_aside_rules", []):
            if r.get("field") not in SET_ASIDE_FIELDS or r.get("side", "both") not in ("sap", "bank", "both"):
                raise ValueError(f"Unknown set-aside rule {r.get('name')!r}: field {r.get('field')!r}")
            rules.append(SetAsideRule(str(r["name"]), r["field"], str(r["value"]), r.get("side", "both"),
                                      bool(r.get("enabled", True))))
        return cls(**values, patterns=patterns or DEFAULT_PATTERNS, set_aside_rules=tuple(rules))
