"""Golden test on the real August 2026 files of HDFC A/c 2340, the payment account (the files are named
"2330", but they hold 2340's statement: the evening sweeps come in from the 2330 collection account).
Runs only where the real data exists."""

import os
from pathlib import Path

import pytest

from recon_core.bank.engine import L1, L4_TEXT, reconcile_bank
from recon_core.bank.loaders import load_gl, load_statement

DATA = Path(os.environ.get("ENIL_BANK_DATA_DIR", Path.home() / "ENIL-Data/bank-reco/2026-08"))
GL_FILE = DATA / "2330 GL DUMP AUGUST MONTH.xlsx"
BANK_FILE = DATA / "2330 HDFC AS ON AUG MONTH.xls.xlsx"

pytestmark = pytest.mark.skipif(not GL_FILE.exists(), reason="real August data not available")


@pytest.fixture(scope="module")
def august():
    return reconcile_bank(load_gl(GL_FILE), load_statement(BANK_FILE))


def test_files_load_and_tie(august):
    assert august.month == "2026-08"
    assert len(august.gl.lines) == 1914 and august.gl.totals_row_paise == 1_355_967
    assert len(august.bank.lines) == 1182 and august.bank.opening_paise == 0 and august.bank.closing_paise == 0
    assert not [p for p in august.problems if p.level == "error"]
    assert august.controls_ok


def test_levels(august):
    levels = {l["level"]: l["matches"] for l in august.summary["levels"]}
    assert levels[L1] == 1049  # Finance's first rule does most of the work
    assert levels == {
        "L1 Document number": 1049, "L2 Reference": 68, "L2 Reference (partial)": 1, "SAP reversal pair": 215,
        "Bank reversal pair": 1, "L2 Reference (rounding / late)": 4, "L4 Group by reference": 2,
        "L4 Group by date + text": 2, "L3 Amount + date": 49,
        "L2 Same narration": 2,  # two pairs that L3 used to take on amount and date
    }


def test_salary_bulk_transfers(august):
    salary = sorted(m["bank_amount"] for m in august.matches if m["level"] == L4_TEXT)
    assert salary == [-6_968_690_900, -156_477_800]


def test_open_items(august):
    counts = august.summary["counts"]
    assert (counts["sap_open"], counts["bank_open"], counts["flagged"]) == (6, 2, 8)
    brs = august.summary["brs"]
    assert {c["category"]: c["amount"] for c in brs["open_bank"]} == {
        "Cheque cleared by bank, not in this month's SAP lines (issued earlier?)": -3_187_500}
    assert brs["open_sap_total"] == -2_366_355 - 31 + 534_822
    assert brs["implied_sap_opening"] == 0
