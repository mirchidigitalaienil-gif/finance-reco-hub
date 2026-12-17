import random

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from recon_core.bank.engine import L1, L2, L2T, L3, L4_REF, L4_TEXT, P0, P0B, reconcile_bank
from recon_core.bank.loaders import load_gl, load_statement
from recon_core.normalize import to_iso_date
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc


@pytest.fixture
def run(tmp_path):
    def _run(gl_lines, bank_lines, **kwargs):
        gl = load_gl(write_gl(tmp_path / "gl.xlsx", gl_lines))
        bank = load_statement(write_hdfc(tmp_path / "bank.xlsx", bank_lines))
        return reconcile_bank(gl, bank, **kwargs)
    return _run


def level_of(result, line_side, key, value):
    for line in result.lines:
        if line["side"] == line_side and line.get(key) == value:
            return line["level"]
    raise AssertionError(f"no {line_side} line with {key}={value}")


def test_dates_are_read_in_common_formats():
    assert to_iso_date("2026-08-04 00:00:00") == "2026-08-04"
    assert to_iso_date("04.08.2026") == "2026-08-04"
    assert to_iso_date("04/08/2026") == "2026-08-04"
    assert to_iso_date("46238") == "2026-08-04"
    assert to_iso_date("") == ""


def test_each_matching_level(run):
    gl = [
        Gl("4060005231", "2026-08-04", -15000, assignment="608049988468"),            # doc no in narration
        Gl("4060005300", "2026-08-05", -2500, assignment="608050000001"),             # UTR
        Gl("4060005301", "2026-08-05", -1600, check_no="54829", assignment="4060005301"),  # cheque, presented late
        Gl("4060005400", "2026-08-06", -5000, assignment="UTR111222333"),             # reversed inside SAP
        Gl("4060005401", "2026-08-06", 5000, assignment="UTR111222333", clearing="4060005401"),
        Gl("2550007662", "2026-08-24", 15679, assignment="IN22624100564333", doc_type="CR"),  # rounding + late
        Gl("4050000948", "2026-08-26", -18, assignment="NCB2723883182581", doc_type="KZ"),    # GST 9 + 9
        Gl("4300000001", "2026-08-31", -100000, text="SALARY AUG 2026", doc_type="ES"),       # bulk salary
        Gl("4300000002", "2026-08-31", -50000, text="SALARY AUG 2026", doc_type="ES"),
        Gl("4060009999", "2026-08-12", -777.77),                                              # amount + date
    ]
    bank = [
        Bank("2026-08-04", "4060005231-04 08 2026-HDFCECUR6", -15000, "608049988468"),
        Bank("2026-08-05", "NEFT DR-VENDOR", -2500, "608050000001"),
        Bank("2026-08-20", "Chq Paid-CTS S6-MUMB-VODAFONE", -1600, "54829"),
        Bank("2026-08-29", "NEFT Cr-ICIC0099999-ICICI LOMBARD-IN22624100564333", 15678.61, "IN22624100564333"),
        Bank("2026-08-26", "CGST-OTHER INCOME CORPORATE-NCB2723883182581", -9, "NCB2723883182581"),
        Bank("2026-08-26", "SGST-OTHER INCOME CORPORATE-NCB2723883182581", -9, "NCB2723883182581"),
        Bank("2026-08-31", "ENILTRF3108.001 31082026", -150000, "608315746575"),
        Bank("2026-08-13", "IMPS-SOMEONE", -777.77, "XYZ"),
        Bank("2026-08-11", "3215592448735-SBIEPAY", -7510, "608115608822"),                 # debit + refund
        Bank("2026-08-13", "SBIEPAY trandt 110826 REF 3215592448735", 7510, ""),
    ]
    r = run(gl, bank)
    assert level_of(r, "sap", "doc_no", "4060005231") == L1
    assert level_of(r, "sap", "doc_no", "4060005300") == L2
    assert level_of(r, "sap", "doc_no", "4060005301") == L2
    assert level_of(r, "sap", "doc_no", "4060005400") == P0
    assert level_of(r, "sap", "doc_no", "2550007662") == L2T
    assert level_of(r, "sap", "doc_no", "4050000948") == L4_REF
    assert level_of(r, "sap", "doc_no", "4300000001") == L4_TEXT
    assert level_of(r, "sap", "doc_no", "4060009999") == L3
    assert level_of(r, "bank", "reference", "608115608822") == P0B
    assert r.summary["counts"]["sap_open"] == 0 and r.summary["counts"]["bank_open"] == 0
    flagged = {m["level"]: m["flags"] for m in r.matches if m["flags"]}
    assert flagged[L2T] == ["rounding Rs 0.39", "5 days apart"]
    assert r.controls_ok


def test_ambiguous_amounts_are_left_for_people(run):
    gl = [Gl("4060000001", "2026-08-10", -500), Gl("4060000002", "2026-08-10", -500)]
    bank = [Bank("2026-08-10", "IMPS A", -500, "R1"), Bank("2026-08-11", "IMPS B", -500, "R2")]
    r = run(gl, bank)
    assert r.summary["counts"]["sap_open"] == 2 and r.summary["counts"]["bank_open"] == 2


def test_open_items_are_classified(run):
    gl = [Gl("4060000010", "2026-08-31", -900, assignment="608999"),
          Gl("4060000011", "2026-08-31", 2635.02, assignment="STALE CHEQUE", doc_type="SA",
             text="AUG'26#CHQ#54793#4060001252")]
    bank = [Bank("2026-08-24", "24082026 CSD SIGN VERF CHGS", -100, ""),
            Bank("2026-08-05", "Chq Paid-CTS S3-RK S-MD ASHAD", -29375, "54825"),
            Bank("2026-08-29", "INT.CR FOR AUG", 450, "")]
    r = run(gl, bank)
    cats = {l.get("doc_no") or l["description"]: (l["category"], l["proposed_entry"]) for l in r.lines}
    assert cats["4060000010"][0] == "Payment in SAP, not yet debited by the bank"
    assert cats["4060000011"][0].startswith("Stale cheque")
    assert cats["24082026 CSD SIGN VERF CHGS"] == ("Bank charge not booked in SAP",
                                                   "Dr Bank charges (and GST input credit) / Cr Bank")
    assert cats["Chq Paid-CTS S3-RK S-MD ASHAD"][0].startswith("Cheque cleared by bank")
    assert cats["INT.CR FOR AUG"][0] == "Interest not booked in SAP"


def test_prior_month_open_items_are_carried_and_cleared(run):
    prior = [{"doc_no": "4060001111", "date": "2026-07-29", "amount": -2937500, "assignment": "4060001111",
              "check_no": "54825", "refs": ["4060001111", "54825"], "text": "", "reference": "", "header_text": "",
              "clearing_doc": "", "side": "sap", "gl_account": "34201512"}]
    bank = [Bank("2026-08-05", "Chq Paid-CTS S3-RK S-MD ASHAD", -29375, "54825")]
    r = run([Gl("4060000020", "2026-08-12", -10, assignment="608000000111")],
            bank + [Bank("2026-08-12", "NEFT", -10, "608000000111")], prior_open_items=prior)
    assert level_of(r, "sap", "doc_no", "4060001111") == L2
    assert r.summary["counts"]["prior_items"] == 1 and r.summary["counts"]["bank_open"] == 0


def test_brs_ties_when_sap_opening_is_given(run):
    gl = [Gl("4060000030", "2026-08-31", -900, assignment="608123")]   # issued, not presented
    bank = [Bank("2026-08-10", "CHGS", -100, "")]                       # charge not booked in SAP
    brs = run(gl, bank, sap_opening_paise=0).summary["brs"]
    # SAP -900 = bank -100 + cheque not presented (-900) - charge not in SAP (-100)
    assert brs["bank_closing"] == -10000 and brs["sap_closing"] == -90000
    assert brs["implied_sap_closing"] == -90000 and brs["difference"] == 0
    wrong = run(gl, bank, sap_opening_paise=5000).summary
    assert wrong["brs"]["difference"] == 5000
    assert not all(c["ok"] for c in wrong["controls"])


def test_broken_statement_is_rejected(tmp_path):
    lines = [Bank("2026-08-01", "A", -100, "1"), Bank("2026-08-01", "B", -200, "2"), Bank("2026-08-02", "C", 300, "3")]
    stmt = load_statement(write_hdfc(tmp_path / "b.xlsx", lines, drop_row=1))
    assert any("Balance break" in p.message for p in stmt.problems)
    stmt = load_statement(write_hdfc(tmp_path / "c.xlsx", lines, total_credit=999))
    assert any("Total row" in p.message for p in stmt.problems)


def test_gl_totals_row_must_tie(tmp_path):
    gl = load_gl(write_gl(tmp_path / "gl.xlsx", [Gl("1", "2026-08-01", -5)], totals=-6))
    assert any("totals row" in p.message for p in gl.problems)


def test_month_mismatch_is_an_error(run):
    r = run([Gl("1", "2026-07-01", -5, assignment="X12345678")], [Bank("2026-08-01", "A", -5, "X12345678")])
    assert any("Month mismatch" in p.message for p in r.problems)


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(0, 10_000))
def test_every_line_lands_in_one_bucket(run, seed):
    rng = random.Random(seed)
    gl, bank = [], []
    for i in range(rng.randint(5, 40)):
        amount = -round(rng.uniform(10, 50_000), 2)
        day = f"2026-08-{rng.randint(1, 28):02d}"
        doc, utr = f"40600{i:05d}", f"6080{i:08d}"
        gl.append(Gl(doc, day, amount, assignment=rng.choice([utr, doc, "JATN SHAH"])))
        if rng.random() < 0.85:
            bank.append(Bank(day, rng.choice([f"{doc}-HDFCECUR6", "NEFT DR"]), amount, rng.choice([utr, ""])))
    if rng.random() < 0.5:
        bank.append(Bank("2026-08-15", "CHGS", -118, ""))
    r = run(gl, bank)
    assert r.controls_ok
    assert r.summary["counts"]["sap_matched"] + r.summary["counts"]["sap_open"] == len(gl)
