"""Cheques presented late, month-end batches paid next month, stale cheques. Synthetic data only."""

import pytest

from recon_core.bank.engine import (L2, L3_BOOKED_LATER, L3_CHEQUE, L4_TYPE, OPEN_CHEQUE, P0_STALE, STALE_CHEQUE,
                                    reconcile_bank)
from recon_core.bank.loaders import cheque_number, load_gl, load_statement, ref_key
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc


@pytest.fixture
def run(tmp_path):
    def _run(gl_lines, bank_lines, **kwargs):
        gl = load_gl(write_gl(tmp_path / "gl.xlsx", gl_lines))
        bank = load_statement(write_hdfc(tmp_path / "bank.xlsx", bank_lines))
        return reconcile_bank(gl, bank, **kwargs)
    return _run


def carried(result):
    """What the next month's run receives: this run's open SAP lines."""
    return [{k: v for k, v in l.items() if k not in ("match_id", "level", "category", "proposed_entry")}
            for l in result.lines if l["side"] == "sap" and not l.get("match_id")]


def line(result, side, **where):
    found = [l for l in result.lines if l["side"] == side and all(l.get(k) == v for k, v in where.items())]
    assert len(found) == 1, found
    return found[0]


def test_cheque_numbers_compare_without_leading_zeros():
    assert ref_key("054825") == ref_key("54825") == "54825"
    assert ref_key("UTR0012") == "UTR0012"  # only all-digit values lose their zeros
    assert cheque_number({"check_no": "054825"}) == "54825"
    assert cheque_number({"check_no": "608049988468"}) == ""  # 12 digits: an e-payment reference, not a cheque
    assert cheque_number({"check_no": "H00000012345"}) == ""


def test_cheque_presented_two_months_later_matches_its_carried_line(run):
    june = run([Gl("4060000100", "2026-06-10", -2000, check_no="054830", assignment="4060000100"),
                Gl("4060000101", "2026-06-11", -10, assignment="606110000001")],
               [Bank("2026-06-11", "NEFT", -10, "606110000001")])
    assert line(june, "sap", doc_no="4060000100")["category"] == OPEN_CHEQUE
    july = run([Gl("4060000200", "2026-07-03", -10, assignment="607030000001")],
               [Bank("2026-07-03", "NEFT", -10, "607030000001")], prior_open_items=carried(june))
    assert line(july, "sap", doc_no="4060000100")["category"] == OPEN_CHEQUE  # still out, still a cheque
    august = run([Gl("4060000300", "2026-08-03", -10, assignment="608030000001")],
                 [Bank("2026-08-03", "NEFT", -10, "608030000001"),
                  Bank("2026-08-20", "Chq Paid-CTS S6-MUMB-VENDOR", -2000, "54830")], prior_open_items=carried(july))
    assert line(august, "sap", doc_no="4060000100")["level"] == L2
    assert august.summary["counts"]["sap_open"] == 0 and august.summary["counts"]["bank_open"] == 0
    assert august.controls_ok


def test_unpresented_cheque_over_three_months_is_stale(run):
    june = run([Gl("4060000400", "2026-06-01", -2635.02, check_no="054793")], [Bank("2026-06-30", "CHGS", -1, "")])
    sept = run([Gl("4060000500", "2026-09-04", -10, assignment="609040000001")],
               [Bank("2026-09-04", "NEFT", -10, "609040000001")], prior_open_items=carried(june))
    stale = line(sept, "sap", doc_no="4060000400")
    assert stale["category"] == STALE_CHEQUE and "Write the cheque back" in stale["proposed_entry"]


def test_cheque_paid_without_its_number_in_sap_matches_on_amount(run):
    r = run([Gl("4060000600", "2026-04-16", -71656, assignment="4060000600")],  # no cheque number in SAP
            [Bank("2026-04-21", "Chq Paid-CTS S3-VENDOR", -71656, "51234")])
    m = next(m for m in r.matches if m["level"] == L3_CHEQUE)
    assert m["flags"] == ["5 days apart", "matched on amount only"]


def test_cheque_with_another_number_is_not_matched_on_amount(run):
    r = run([Gl("4060000610", "2026-04-16", -71656, check_no="051111")],
            [Bank("2026-04-21", "Chq Paid-CTS S3-VENDOR", -71656, "52222")])
    assert r.summary["counts"]["sap_open"] == 1 and r.summary["counts"]["bank_open"] == 1


def test_month_end_salary_paid_next_month_in_two_debits(run):
    salary = [Gl(f"43000000{i:02d}", "2026-04-30", -1000 - i, text=f"SALARY APR EMP{i}", doc_type="ES",
                 gl_account="34201901") for i in range(6)]
    april = run(salary, [Bank("2026-04-30", "CHGS", -1, "")])
    assert april.summary["counts"]["sap_open"] == 6  # really not paid yet on 30 April
    total = sum(l.amount for l in salary)
    may = run([Gl("4060000700", "2026-05-06", -10, assignment="605060000001")],
              [Bank("2026-05-05", "ENILTRF0505.001", -4000, "605050000001"),
               Bank("2026-05-05", "ENILTRF0505.002", round(total + 4000, 2), "605050000002"),
               Bank("2026-05-06", "NEFT", -10, "605060000001")], prior_open_items=carried(april))
    m = next(m for m in may.matches if m["level"] == L4_TYPE)
    assert len(m["gl"]) == 6 and len(m["bank"]) == 2 and m["diff"] == 0
    assert may.summary["counts"]["sap_open"] == 0 and may.summary["counts"]["bank_open"] == 0


def test_stale_write_back_cancels_the_original_cheque(run):
    april = run([Gl("4060001252", "2026-04-28", -11352, check_no="054793"),
                 Gl("4060001253", "2026-04-28", -11352, check_no="054794")],  # same amount: the text decides
                [Bank("2026-04-30", "CHGS", -1, "")])
    july = run([Gl("4060009000", "2026-07-31", 11352, assignment="STALE CHEQUE", reference="STALE CHQ-54793",
                   doc_type="SA", text="APR'26#CHQ#54793#4060001252")],
               [Bank("2026-07-31", "CHGS", -1, "")], prior_open_items=carried(april))
    m = next(m for m in july.matches if m["level"] == P0_STALE)
    assert "document number" in m["reason"] and m["bank"] == []
    assert line(july, "sap", doc_no="4060001252")["match_id"] == m["id"]
    assert line(july, "sap", doc_no="4060001253")["category"] == STALE_CHEQUE  # 94 days, never presented
    assert july.controls_ok


def test_a_few_lines_from_the_previous_month_are_a_warning(tmp_path):
    lines = [Gl(f"40600{i:05d}", "2026-04-10", -5) for i in range(20)] + [Gl("4060099999", "2026-03-31", 5)]
    gl = load_gl(write_gl(tmp_path / "gl.xlsx", lines))
    assert gl.month == "2026-04"
    assert [p.level for p in gl.problems if "outside 2026-04" in p.message] == ["warning"]
    many = [Gl(f"40600{i:05d}", "2026-04-10", -5) for i in range(20)] + [
        Gl(f"40700{i:05d}", "2026-03-31", 5) for i in range(15)]
    assert any(p.level == "error" for p in load_gl(write_gl(tmp_path / "gl2.xlsx", many)).problems)


def carried_bank(result):
    return [{k: v for k, v in l.items() if k not in ("match_id", "level", "category", "proposed_entry")}
            for l in result.lines if l["side"] == "bank" and not l.get("match_id")]


def test_bank_line_carried_and_booked_in_sap_next_month(run):
    june = run([Gl("4060000800", "2026-06-12", -10, assignment="606120000001")],
               [Bank("2026-06-12", "NEFT", -10, "606120000001"), Bank("2026-06-30", "IMPS-UNKNOWN PARTY", -4500, "X1"),
                Bank("2026-06-30", "30062026 CSD SIGN VERF CHGS", -118, "")])
    assert june.summary["counts"]["bank_open"] == 2
    july = run([Gl("4060000900", "2026-07-06", -4500, assignment="KZ0001", doc_type="KZ"),   # booked late by Finance
                Gl("4060000901", "2026-07-02", -118, assignment="CHG0630", doc_type="SA"),
                Gl("4060000902", "2026-07-08", -20, assignment="607080000001")],
               [Bank("2026-07-08", "NEFT", -20, "607080000001")],
               prior_open_items=carried(june), prior_bank_items=carried_bank(june))
    counts = july.summary["counts"]
    assert counts["prior_bank_items"] == 2 and counts["bank_lines"] == 1
    assert counts["sap_open"] == 0 and counts["bank_open"] == 0
    late = next(m for m in july.matches if m["level"] == L3_BOOKED_LATER)
    assert late["bank_amount"] == -450_000 and "matched on amount only" in late["flags"]
    assert july.summary["brs"]["bank_movement"] == -2_000  # carried lines were June's movement, not July's
    assert july.controls_ok


def test_carried_bank_line_still_open_says_so(run):
    june = run([Gl("4060001000", "2026-06-12", -10, assignment="606120000002")],
               [Bank("2026-06-12", "NEFT", -10, "606120000002"), Bank("2026-06-30", "IMPS-UNKNOWN PARTY", -4500, "X2")])
    july = run([Gl("4060001100", "2026-07-08", -20, assignment="607080000002")],
               [Bank("2026-07-08", "NEFT", -20, "607080000002")], prior_bank_items=carried_bank(june))
    line_ = line(july, "bank", reference="X2")
    assert line_["category"] == "Earlier month's bank line, still not booked in SAP" and line_["prior"]
    assert july.controls_ok


def test_same_narration_pairs_returned_payments_of_equal_amounts(run):
    from recon_core.bank.engine import L2_TEXT
    accounts = ("502000578001", "501001362002", "501001568003")
    gl = [Gl(f"25500001{i}", "2026-05-05", 5000, assignment="605050001111", doc_type="CR",
             text=f"REV: 00600310009999 TO {a}") for i, a in enumerate(accounts)]
    bank = [Bank("2026-05-05", f"REV: 00600310009999 TO {a}", 5000, "605050001111") for a in reversed(accounts)]
    r = run(gl, bank)
    assert [m["level"] for m in r.matches] == [L2_TEXT] * 3
    by = {l["id"]: l for l in r.lines}
    assert all(by[m["gl"][0]]["text"] == by[m["bank"][0]]["description"] for m in r.matches)


def test_short_narrations_do_not_pair(run):
    r = run([Gl("4060000001", "2026-08-10", -500, text="NEFT"), Gl("4060000002", "2026-08-10", -500, text="NEFT")],
            [Bank("2026-08-10", "NEFT", -500, "R1"), Bank("2026-08-11", "NEFT", -500, "R2")])
    assert r.summary["counts"]["sap_open"] == 2


def test_payment_refund_and_payment_again_pair_by_day(run):
    from recon_core.bank.engine import L2T
    gl = [Gl("4050000001", "2026-04-18", -438, assignment="NCB2604180001", doc_type="KZ"),
          Gl("2550000001", "2026-04-18", 437.78, assignment="NCB2604180001", doc_type="CR",
             text="REFUND NCB2604180001 PORTAL FEE APR"),
          Gl("4050000002", "2026-04-20", -438, assignment="NCB2604180001", doc_type="KZ")]
    bank = [Bank("2026-04-18", "PORTAL FEE NCB2604180001", -437.78, "NCB2604180001"),
            Bank("2026-04-18", "REFUND NCB2604180001 PORTAL FEE APR", 437.78, "NCB2604180001"),
            Bank("2026-04-20", "PORTAL FEE NCB2604180001", -437.78, "NCB2604180001")]
    r = run(gl, bank)
    by = {l["id"]: l for l in r.lines}
    pairs = sorted((by[m["gl"][0]]["date"], by[m["gl"][0]]["amount"], by[m["bank"][0]]["date"], m["level"])
                   for m in r.matches if m["gl"] and m["bank"])
    assert [p[:3] for p in pairs] == [("2026-04-18", -43_800, "2026-04-18"), ("2026-04-18", 43_778, "2026-04-18"),
                                     ("2026-04-20", -43_800, "2026-04-20")]  # each payment with its own day's debit
    assert [p[3] for p in pairs if p[1] < 0] == [L2T, L2T]
    assert r.summary["counts"]["sap_open"] == 0 and r.summary["counts"]["bank_open"] == 0


def test_knock_off_pairs_posting_and_reversal_when_assignment_is_a_name(run):
    from recon_core.bank.engine import L2_PARTIAL, P0
    gl = [Gl("4000000559", "2026-04-20", -3540, assignment="A PERSON", text="605207020717", doc_type="KA"),
          Gl("4000000561", "2026-04-20", 3540, assignment="A PERSON", text="605207020717", doc_type="KA"),
          Gl("4050000128", "2026-04-20", -3540, assignment="A PERSON", text="605207020717", doc_type="KZ")]  # the real one
    bank = [Bank("2026-04-20", "605207020717TENDER FEE", -3540, "HDFCCH01008180056")]
    r = run(gl, bank)
    levels = {tuple(sorted(m["gl"])): m["level"] for m in r.matches}
    by = {l["doc_no"]: l["id"] for l in r.lines if l["side"] == "sap"}
    assert levels[tuple(sorted([by["4000000559"], by["4000000561"]]))] == P0  # posted and reversed
    assert levels[(by["4050000128"],)] == L2_PARTIAL  # the real payment found its bank line
    assert r.summary["counts"]["sap_open"] == 0 and r.summary["counts"]["bank_open"] == 0


def test_clearing_document_decides_when_sap_reversed_a_paid_payment(run):
    from recon_core.bank.engine import P0
    gl = [Gl("4050000197", "2026-04-20", -682.04, assignment="NCB2604200197", doc_type="KZ", clearing="4050000314"),
          Gl("4050000314", "2026-04-20", 682.04, assignment="A PERSON", doc_type="KZ", clearing="4050000314")]
    bank = [Bank("2026-04-20", "GST PAYMENT NCB2604200197", -682.04, "NCB2604200197")]
    r = run(gl, bank)
    assert [m["level"] for m in r.matches] == [P0]  # SAP cleared them against each other
    open_bank = [l for l in r.lines if l["side"] == "bank" and not l.get("match_id")]
    assert [l["category"] for l in open_bank] == ["Paid by the bank, but the SAP payment was reversed"]
    assert "4050000314" in open_bank[0]["proposed_entry"]
    assert r.summary["counts"]["sap_open"] == 0 and r.controls_ok


def test_bank_line_freed_by_clearing_finds_the_rebooked_payment(run):
    from recon_core.bank.engine import L3, P0
    gl = [Gl("4050000648", "2026-06-19", -536, assignment="NCB2606190648", doc_type="KZ", clearing="4050000669"),
          Gl("4050000669", "2026-06-19", 536, assignment="A PERSON", doc_type="KZ", clearing="4050000669"),
          Gl("2220000182", "2026-06-20", -536, assignment="A PERSON", doc_type="BS")]  # booked again next day
    bank = [Bank("2026-06-19", "PROF TAX NCB2606190648", -536, "NCB2606190648")]
    r = run(gl, bank)
    assert sorted(m["level"] for m in r.matches) == sorted([P0, L3])
    assert r.summary["counts"]["sap_open"] == 0 and r.summary["counts"]["bank_open"] == 0


def test_payment_booked_in_sap_a_week_after_the_bank_same_month(run):
    from recon_core.bank.engine import L3_BOOKED_LATER
    r = run([Gl("4050000014", "2026-04-21", -354000, assignment="A PERSON", reference="2026-27/822", doc_type="KZ",
                text="LISTING FEES APRIL26-MAR27")],
            [Bank("2026-04-14", "604141445395PD NSE FOR FY 2627 INV 822", -354000, "HDFCH00933163611")])
    m = r.matches[0]
    assert m["level"] == L3_BOOKED_LATER and "7 days apart" in m["flags"] and "matched on amount only" in m["flags"]
    assert r.summary["counts"]["sap_open"] == 0 and r.summary["counts"]["bank_open"] == 0
