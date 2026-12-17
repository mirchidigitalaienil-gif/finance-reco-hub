"""Turn raw cell text into exact values.

Excel exports hand us numbers as text such as "5171", "5171.0" or "760227.12".
Money is held as integer paise and durations as integer hundredths, so sums are exact.
"""

import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


class ValueProblem(ValueError):
    """A cell could not be read as the expected kind of value."""


def _decimal(text: str | None) -> Decimal | None:
    if text is None:
        return None
    cleaned = str(text).strip().replace(",", "")
    if cleaned == "" or cleaned.lower() in {"nan", "none", "#n/a"}:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueProblem(f"not a number: {text!r}") from exc
    if not value.is_finite():
        raise ValueProblem(f"not a number: {text!r}")
    return value


def to_int_id(text: str | None) -> int:
    """Release order, agreement ID, GL account... Blank means 0."""
    value = _decimal(text)
    if value is None:
        return 0
    if value != value.to_integral_value():
        raise ValueProblem(f"ID has decimals: {text!r}")
    return int(value)


def id_text(text: str | None) -> str:
    """ID as clean text ("5087.0" -> "5087"); blank stays blank."""
    value = _decimal(text)
    if value is None:
        return ""
    if value != value.to_integral_value():
        return str(text).strip()
    return str(int(value))


def to_hundredths(text: str | None) -> int:
    """Amounts (paise) and durations: value x 100, rounded half up. Blank means 0."""
    value = _decimal(text)
    if value is None:
        return 0
    return int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))


_DRCR_SUFFIX = re.compile(r"^(.*?)[\s(]*\b(CR|DR)\.?\)?$", re.IGNORECASE)


def to_bank_amount(text: str | None) -> int:
    """Bank statement amounts as paise. Besides plain numbers accepts '₹1,234.50', 'INR 1234',
    '(1,234.00)' and '1234.00-' (negative), '1,234.00 Cr' / '1,234.00 Dr' and a lone '-' (zero)."""
    if text is None:
        return 0
    cleaned = str(text).strip().replace("₹", "").replace(",", "")
    cleaned = re.sub(r"^(INR|RS\.?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
    if cleaned in {"", "-", "--"}:
        return 0
    sign = 1
    suffix = _DRCR_SUFFIX.match(cleaned)
    if suffix:
        cleaned, sign = suffix.group(1).strip(), -1 if suffix.group(2).upper() == "DR" else 1
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned, sign = cleaned[1:-1].strip(), -sign
    if cleaned.endswith("-") and len(cleaned) > 1:
        cleaned, sign = cleaned[:-1].strip(), -sign
    return sign * to_hundredths(cleaned)


# Day first only: Indian banks and SAP India never put the month first.
_DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%d/%m/%y",
                 "%d-%m-%y", "%d.%m.%y", "%d-%b-%y", "%d %b %y", "%d/%b/%Y", "%d-%B-%Y", "%d %B %Y",
                 "%d %b, %Y", "%Y/%m/%d")
_TIME_SUFFIX = re.compile(r"\s+\d{1,2}:\d{2}(:\d{2})?(\s*[AP]M)?$", re.IGNORECASE)
_EXCEL_EPOCH = date(1899, 12, 30)


def to_iso_date(text: str | None) -> str:
    """Dates as 'YYYY-MM-DD'. Accepts '2026-08-04 00:00:00', '04.08.2026', '04/08/2026', Excel serials.
    Blank stays blank."""
    if text is None:
        return ""
    cleaned = str(text).strip()
    if cleaned == "" or cleaned.lower() in {"nan", "none", "00.00.0000"}:
        return ""
    head = cleaned.split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2}", cleaned) else _TIME_SUFFIX.sub("", cleaned)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(head, fmt).date().isoformat()
        except ValueError:
            continue
    if re.fullmatch(r"\d{5}(\.0+)?", cleaned):  # Excel serial day number
        return (_EXCEL_EPOCH + timedelta(days=int(float(cleaned)))).isoformat()
    raise ValueProblem(f"not a date: {text!r}")


def clean_text(text: str | None) -> str:
    return "" if text is None else str(text).strip()


def rupees(paise: int) -> str:
    """Display helper: 28514014 -> '285,140.14' (plain grouping, sign kept)."""
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(paise), 100)
    return f"{sign}{whole:,}.{frac:02d}"
