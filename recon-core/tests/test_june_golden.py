"""Golden test on the real June 2026 files. Runs only where the real data exists (never in CI).

Expected numbers reproduce Finance's June working file (ZEMSIS119 report for Jun 2026.xlsb): its Reco
sheet per key, and its exclusion tabs. LEGACY reproduces the Hub's results before the Brand Placement
and duration rules.
"""

import os
from pathlib import Path

import polars as pl
import pytest

from recon_core.normalize import ValueProblem, to_hundredths
from recon_core.revenue.stage1 import LEGACY, reconcile_files
from recon_core.rules import Rule

DATA = Path(os.environ.get("ENIL_DATA_DIR", Path.home() / "ENIL-Data/revenue-reco/2026-06"))
OBR_FILE = DATA / "Final OBR for Jun'2026.xls.xlsb"
EMSIS_FILE = DATA / "Final ZEMSIS119 report for Jun 2026.xls.xlsb"
WORKING_FILE = DATA / "ZEMSIS119 report for Jun 2026.xlsb"  # Finance's own worked file

pytestmark = pytest.mark.skipif(not OBR_FILE.exists(), reason="real June data not available")


@pytest.fixture(scope="module")
def june():
    return reconcile_files(OBR_FILE, EMSIS_FILE)


def test_exclusions_match_finance_tabs(june):
    # EMSIS: Gaana tab 484 = Gaana 171 + In-House 313; BHD_QAR 127; NJ 117; Excluded 5; GL not considered 10.
    expected_rows = {
        "obr": {"Gaana": 171, "In-House": 1010, "Brand licensing": 5, "Deferred revenue": 10,
                "Doha & Bahrain": 144, "New Jersey": 123},
        "emsis": {"Gaana": 171, "In-House": 313, "Brand licensing": 5, "Deferred revenue": 10,
                  "Doha & Bahrain": 127, "New Jersey": 117},
    }
    for side, rules in expected_rows.items():
        got = june.side_totals(side)["excluded_by_rule"]
        assert {name: v["rows"] for name, v in got.items()} == rules
    assert june.side_totals("obr")["excluded_by_rule"]["Gaana"]["net_paise"] == 5_376_693_514


def test_totals_and_gap(june):
    # Equal to the grand totals of Finance's Reco sheet, to the paise.
    assert june.month == "202606"
    assert june.side_totals("obr")["included"]["net_paise"] == 28_646_057_394
    assert june.side_totals("emsis")["included"]["net_paise"] == 28_646_086_803
    assert int(june.keys["gap_paise"].sum()) == -29_409
    assert june.side_totals("obr")["missing_id"]["rows"] == 0
    assert june.controls_ok


def test_brand_placement_and_duration_rules(june):
    obr, emsis = (june.side_totals(s)["adjustments"] for s in ("obr", "emsis"))
    assert obr["brand_placement"] == {"rows": 41, "net_paise": 132_107_766}
    assert emsis["brand_placement"] == {"rows": 63, "net_paise": 132_107_768}
    assert obr["duration_not_counted"]["rows"] == emsis["duration_not_counted"]["rows"] == 55  # CPM + CPV
    assert june.side_totals("obr")["included"]["duration_x100"] == 1_917_919_000


def test_status_counts(june):
    counts = {s: v["keys"] for s, v in june.status_summary().items()}
    assert counts == {
        "Matched": 2260, "Rounding": 84, "Amount difference": 2,
        "Duration difference": 0, "Only in OBR": 40, "Only in EMSIS": 0,
    }


def _amt(v):
    try:
        return to_hundredths(v)
    except (ValueProblem, TypeError):
        return None


@pytest.mark.skipif(not WORKING_FILE.exists(), reason="Finance's working file not available")
def test_every_key_equals_finance_reco_sheet(june):
    import fastexcel

    reco = fastexcel.read_excel(str(WORKING_FILE)).load_sheet("Reco", header_row=None, dtypes="string").to_polars()
    cols = reco.columns
    for side, (c_key, c_net) in (("obr", (0, 1)), ("emsis", (4, 5))):
        finance = {str(k).strip(): _amt(n) for k, n in zip(reco[cols[c_key]].to_list(), reco[cols[c_net]].to_list())
                   if k and "&" in str(k) and _amt(n) is not None}
        hub = {k: n for k, n in june.keys.select("key", f"{side}_paise").iter_rows() if n is not None}
        assert hub == finance, side


def test_legacy_logic_reproduces_earlier_results():
    old_rules = (
        Rule("Gaana", "deal_group", "equals", ("Gaana",)),
        Rule("Brand licensing", "deal_group", "equals", ("BRAND LICENSING",)),
        Rule("Deferred revenue", "gl_account", "equals", ("24000601",)),
        Rule("International stations", "channel_id", "equals", ("5087", "5088", "5090")),
    )
    old = reconcile_files(OBR_FILE, EMSIS_FILE, rules=old_rules, logic=LEGACY)
    assert old.side_totals("obr")["included"]["net_paise"] == 28_513_949_628
    assert old.side_totals("emsis")["included"]["net_paise"] == 28_513_979_035
    assert int(old.keys["gap_paise"].sum()) == -29_407


def test_real_differences(june):
    diffs = june.keys.filter(pl.col("status") == "Amount difference").sort("key")
    assert diffs.select("key", "gap_paise").rows() == [("2994&0", -21_888), ("4748&0", -1_152)]
    only_obr = june.keys.filter(pl.col("status") == "Only in OBR")
    assert only_obr["zero_value"].all()


@pytest.mark.skipif(not WORKING_FILE.exists(), reason="Finance's working file not available")
def test_final_emsis_reproduces_finance_file(june, tmp_path):
    """The Final EMSIS download equals Finance's worked file on all 68 columns, every tab.

    Known, deliberate differences: the Hub keeps EMSIS's full advertiser name (Finance's sheet shortens
    152 of them), and Finance left out 3 Brand Placement rows (Rs 80,955) that the rule fills.
    Finance's 27 hand-typed rows (no bill number) are not EMSIS data and are not compared.
    """
    from collections import Counter

    import fastexcel

    from recon_core.revenue.final_emsis import write_final_emsis

    finance = fastexcel.read_excel(str(WORKING_FILE))
    out = tmp_path / "final.xlsx"
    stats = write_final_emsis(june, EMSIS_FILE, out)
    assert {t: s["rows"] for t, s in stats["tabs"].items()} == {
        "Final ZEMSIS119 report for Jun ": 15_523, "GL not considered": 10, "Excluded": 5, "Gaana": 484,
        "BHD_QAR": 127, "NJ": 117,
    }
    assert stats["brand_placement"] == {"rows": 63, "net_paise": 132_107_768}

    def norm(v):
        text = "" if v is None else str(v).strip().removesuffix(" 00:00:00")
        try:
            return f"{round(float(text), 2):.2f}"
        except ValueError:
            return text

    ours = fastexcel.read_excel(str(out))
    for tab in stats["tabs"]:
        a = ours.load_sheet(tab, dtypes="string").to_polars()
        b = finance.load_sheet(tab, dtypes="string").to_polars()
        if tab.startswith("Final"):
            b = b.filter(b["Bill no"].is_not_null())
        skip = {0, 17}  # Sl.No. (row order) and Adv Name (see above)
        rows = lambda df: Counter(tuple(norm(x) for i, x in enumerate(r) if i not in skip)
                                  for r in df.select(df.columns[:68]).iter_rows())
        only_ours, only_finance = rows(a) - rows(b), rows(b) - rows(a)
        assert not only_finance, tab
        assert sum(only_ours.values()) == (3 if tab.startswith("Final") else 0), tab  # the 3 rows Finance left out
