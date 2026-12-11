"""Any bank's statement: layout detection, the generic loader and its balance checks. Synthetic data only."""

import string
from datetime import date, timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from recon_core.bank.detect import detect, draft_layout, role_of_header
from recon_core.bank.layouts import HDFC_LAYOUT, Layout, recognise
from recon_core.bank.loaders import load_statement
from recon_core.io.xlsx_reader import ReadProblem, read_grid
from recon_core.normalize import ValueProblem, to_bank_amount, to_iso_date
from recon_core.testing.bank_synthetic import STYLE_SUFFIX, STYLES, Bank, write_hdfc, write_statement

LINES = [
    Bank("2026-08-04", "4060005231-04 08 2026-HDFCECUR6", -15000, "608049988468"),
    Bank("2026-08-05", "NEFT CR-ACME, LTD", 2500.5, "N123456789"),
    Bank("2026-08-06", "CHQ PAID 54829", -1600, "54829", value_date="2026-08-07"),
    Bank("2026-08-31", "INT.CR", 12.34, ""),
]


def errors(statement):
    return [p.message for p in statement.problems if p.level == "error"]


def detected_layout(path, **kwargs):
    grid = read_grid(path)
    detection = detect(grid)
    return detection, draft_layout(detection, detection.columns, "Test layout", "TEST", **kwargs), grid


def truth(lines):
    return [(l.date, round(l.amount * 100), l.description, l.reference) for l in lines]


def loaded(statement):
    return [(l["date"], l["amount"], l["description"], l["reference"]) for l in statement.lines]


@pytest.mark.parametrize("style", STYLES)
def test_each_style_is_detected_and_loaded(tmp_path, style):
    path = write_statement(tmp_path / f"statement{STYLE_SUFFIX[style]}", LINES, style, opening=100000)
    detection, layout, grid = detected_layout(path)
    assert {"date", "description", "balance"} <= set(detection.columns)
    assert all(detection.confidence[r] == "high" for r in ("date", "description"))
    statement = load_statement(path, layout, grid)
    assert not errors(statement), errors(statement)
    assert loaded(statement) == truth(LINES)
    assert statement.layout.balance_mode == "per_row"
    assert statement.opening_paise == 10_000_000
    assert statement.closing_paise == 10_000_000 + sum(round(l.amount * 100) for l in LINES)
    assert statement.lines[0]["doc_numbers"] == ["4060005231"]  # document-number matching works for any bank
    assert statement.month == "2026-08"


def test_amount_styles_and_two_row_headers(tmp_path):
    styles = {}
    for style in ("icici", "sbi", "axis", "semicolon"):
        path = write_statement(tmp_path / f"s{STYLE_SUFFIX[style]}", LINES, style)
        detection, layout, _ = detected_layout(path)
        styles[style] = (layout.amount_style, detection.header_rows)
    assert styles == {"icici": ("separate", 1), "sbi": ("separate", 2), "axis": ("amount_drcr", 1),
                      "semicolon": ("signed", 1)}


def test_value_date_is_kept(tmp_path):
    path = write_statement(tmp_path / "s.xlsx", LINES, "icici")
    _, layout, grid = detected_layout(path)
    assert load_statement(path, layout, grid).lines[2]["value_date"] == "2026-08-07"


def test_newest_first_statement_is_turned_around(tmp_path):
    path = write_statement(tmp_path / "s.xlsx", LINES, "kotak", opening=5000)
    _, layout, grid = detected_layout(path)
    statement = load_statement(path, layout, grid)
    assert [l["date"] for l in statement.lines] == sorted(l.date for l in LINES)
    assert [l["id"] for l in statement.lines] == ["B1", "B2", "B3", "B4"]


def test_swapped_debit_and_credit_fail_the_balance_check(tmp_path):
    path = write_statement(tmp_path / "s.xlsx", LINES, "icici", opening=100000)
    detection, _, grid = detected_layout(path)
    columns = dict(detection.columns)
    columns["debit"], columns["credit"] = columns["credit"], columns["debit"]
    statement = load_statement(path, draft_layout(detection, columns, "Wrong", "TEST"), grid)
    assert any("running balance does not follow" in e for e in errors(statement))


def test_wrong_sign_fails_the_balance_check(tmp_path):
    path = write_statement(tmp_path / "s.csv", LINES, "semicolon", opening=100000)
    _, layout, grid = detected_layout(path, invert_sign=True)
    assert any("running balance does not follow" in e for e in errors(load_statement(path, layout, grid)))


def test_missing_row_fails_the_balance_check(tmp_path):
    path = write_statement(tmp_path / "s.xlsx", LINES, "sbi", opening=100000, drop_row=1)
    _, layout, grid = detected_layout(path)
    assert any("running balance does not follow" in e for e in errors(load_statement(path, layout, grid)))


def test_statement_without_balance_warns(tmp_path):
    path = write_statement(tmp_path / "s.csv", LINES, "semicolon")
    detection, _, grid = detected_layout(path)
    columns = {k: v for k, v in detection.columns.items() if k != "balance"}
    statement = load_statement(path, draft_layout(detection, columns, "No balance", "TEST"), grid)
    assert not errors(statement)
    assert any("no balance column" in p.message for p in statement.problems)


def test_wrapped_narration_is_joined(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("Date,Narration,Ref,Debit,Credit,Balance\n"
                    "04/08/2026,NEFT DR-VENDOR,R1,100.00,,900.00\n"
                    ",PAYMENT FOR INVOICE 77,,,,\n"
                    "05/08/2026,INT.CR,,,10.00,910.00\n", encoding="utf-8")
    _, layout, grid = detected_layout(path)
    statement = load_statement(path, layout, grid)
    assert statement.lines[0]["description"] == "NEFT DR-VENDOR PAYMENT FOR INVOICE 77"
    assert statement.opening_paise == 100_000 and not errors(statement)


def test_both_debit_and_credit_on_one_row_is_an_error(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("Date,Narration,Debit,Credit,Balance\n04/08/2026,ODD ROW,100.00,50.00,950.00\n", encoding="utf-8")
    _, layout, grid = detected_layout(path)
    assert any("both debit and credit" in e for e in errors(load_statement(path, layout, grid)))


def test_file_without_headings_is_refused(tmp_path):
    path = tmp_path / "notes.csv"
    path.write_text("hello,world\n1,2\n", encoding="utf-8")
    with pytest.raises(ReadProblem, match="could not find the column headings"):
        detect(read_grid(path))


def test_hdfc_export_is_recognised_and_detected(tmp_path):
    path = write_hdfc(tmp_path / "hdfc.xlsx", LINES, opening=1000)
    grid = read_grid(path)
    other = Layout("Other", "OTHER", ("Date", "Narration", "Amount"), {"date": "Date", "description": "Narration",
                                                                       "amount": "Amount"}, "signed")
    assert recognise(grid, [(1, HDFC_LAYOUT), (2, other)]) == (1, HDFC_LAYOUT)
    detection = detect(grid)
    assert {r: detection.headers[c] for r, c in detection.columns.items()} == HDFC_LAYOUT.columns
    statement = load_statement(path, draft_layout(detection, detection.columns, "HDFC", "HDFC"), grid)
    assert statement.layout.balance_mode == "marker_rows" and not errors(statement)


def test_recognise_needs_the_same_header_row(tmp_path):
    icici = write_statement(tmp_path / "a.xlsx", LINES, "icici")
    sbi = write_statement(tmp_path / "b.xlsx", LINES, "sbi")
    _, icici_layout, _ = detected_layout(icici)
    _, sbi_layout, _ = detected_layout(sbi)
    saved = [(1, icici_layout), (2, sbi_layout)]
    assert recognise(read_grid(icici), saved)[0] == 1
    assert recognise(read_grid(sbi), saved)[0] == 2
    hdfc = write_hdfc(tmp_path / "c.xlsx", LINES)
    assert recognise(read_grid(hdfc), saved) is None


def test_layout_json_round_trip_and_checks():
    assert Layout.from_json(HDFC_LAYOUT.to_json()) == HDFC_LAYOUT
    assert HDFC_LAYOUT.problems() == []
    half = HDFC_LAYOUT.with_(columns={"date": "Book Date", "debit": "Debit"})
    assert any("Narration" in p and "Credit" in p for p in half.problems())


@pytest.mark.parametrize("header, role", [
    ("Txn Date", "date"), ("Value Dt", "value_date"), ("Transaction Remarks", "description"),
    ("Withdrawal Amount (INR )", "debit"), ("Deposit Amt.", "credit"), ("Dr / Cr", "drcr"),
    ("Cheque. No./Ref. No.", "reference"), ("CHQNO", "reference"), ("Closing Balance", "balance"),
    ("Amount", "amount"), ("S No.", None), ("Tran. Id", None),
])
def test_header_names(header, role):
    assert role_of_header(header) == role


@pytest.mark.parametrize("text, paise", [
    ("1,23,456.78", 12345678), ("₹1,234.50", 123450), ("INR 1234", 123400), ("(1,234.00)", -123400),
    ("1234.00-", -123400), ("1,234.00 Cr", 123400), ("1,234.00 Dr", -123400), ("12,345.00(Dr)", -1234500),
    ("-", 0), ("", 0), (None, 0), ("-500.25", -50025),
])
def test_bank_amounts(text, paise):
    assert to_bank_amount(text) == paise


def test_bank_amount_rejects_text():
    with pytest.raises(ValueProblem):
        to_bank_amount("ABC")


@pytest.mark.parametrize("text", ["04 Aug 2026", "04-Aug-26", "04/08/2026 10:22:11", "04-08-2026 10:22 AM",
                                  "04.08.26", "4 August 2026", "2026-08-04 00:00:00"])
def test_more_date_formats(text):
    assert to_iso_date(text) == "2026-08-04"


# Random statements in random layouts must come back exactly: dates, amounts, narrations, doc numbers.
words = st.text(alphabet=string.ascii_uppercase + string.digits + " -/", min_size=1, max_size=30).map(str.strip)


@st.composite
def statements(draw):
    count = draw(st.integers(1, 25))
    days = sorted(draw(st.lists(st.integers(0, 30), min_size=count, max_size=count)))
    lines = []
    for day in days:
        paise = draw(st.integers(1, 5_000_000_00)) * draw(st.sampled_from([1, -1]))
        doc = draw(st.one_of(st.none(), st.integers(10**9, 10**10 - 1)))
        text = draw(words) or "TXN"
        description = f"{doc}-{text}" if doc else f"NEFT {text}"
        lines.append(Bank((date(2026, 8, 1) + timedelta(days=day)).isoformat(), description, paise / 100,
                          draw(st.from_regex(r"[A-Z0-9]{6,16}", fullmatch=True))))
    return lines


@given(lines=statements(), style=st.sampled_from(STYLES), opening=st.integers(-10**9, 10**9))
@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_any_layout_round_trips(tmp_path, lines, style, opening):
    path = write_statement(tmp_path / f"p{STYLE_SUFFIX[style]}", lines, style, opening=opening / 100)
    _, layout, grid = detected_layout(path)
    statement = load_statement(path, layout, grid)
    assert not errors(statement), errors(statement)
    spaced = " ".join  # HTML exports collapse repeated spaces; nothing else may change
    assert [(l["date"], l["amount"], spaced(l["description"].split())) for l in statement.lines] == [
        (l.date, round(l.amount * 100), spaced(l.description.split())) for l in lines]
    assert statement.opening_paise == opening
    assert [l["doc_numbers"] for l in statement.lines] == [
        [l.description[:10]] if l.description[:10].isdigit() and l.description[10:11] == "-" else []
        for l in lines]
