"""Golden test for stage 2 on the real July 2026 files. Runs only where the real data exists (never in CI).

Inputs in ~/ENIL-Data/revenue-reco/2026-07/ (outside the repo): the raw July OBR and EMSIS exports (stage 1),
the raw SAP dump `Rev Dump_12.xlsx`, the PTOC report `PTOC.xlsx`, and Adya's worked file
`Rev Dump_Jul26_Working.xlsb` (stations are imported from its Rev Dump_Final sheet, and its yellow columns and
check sheets are the expected result).

File names can be overridden with ENIL_JULY_OBR, ENIL_JULY_EMSIS, ENIL_JULY_SAP, ENIL_JULY_PTOC and
ENIL_JULY_WORKING.
"""

import os
from pathlib import Path

import fastexcel
import polars as pl
import pytest

from recon_core.io.xlsx_reader import read_table
from recon_core.normalize import to_hundredths
from recon_core.revenue.ptoc import load_ptoc
from recon_core.revenue.stage1 import reconcile_files
from recon_core.revenue.stage2 import masters_from_working_file, reconcile_stage2
from recon_core.revenue.stage2_excel import YELLOW, write_rev_dump_final
from recon_core.sources.base import load_source
from recon_core.sources.revenue import SAP_REV

DATA = Path(os.environ.get("ENIL_JULY_DIR", Path.home() / "ENIL-Data/revenue-reco/2026-07"))


def _find(env: str, *patterns: str) -> Path | None:
    if os.environ.get(env):
        return Path(os.environ[env])
    for pattern in patterns:
        found = sorted(p for p in DATA.glob(pattern) if "Working" not in p.name and "Rev Dump" not in p.name)
        if found:
            return found[0]
    return None


OBR_FILE = _find("ENIL_JULY_OBR", "*OBR*Jul*", "*OBR*")
EMSIS_FILE = _find("ENIL_JULY_EMSIS", "*ZEMSIS119*Jul*", "*EMSIS*")
SAP_FILE = Path(os.environ.get("ENIL_JULY_SAP", DATA / "Rev Dump_12.xlsx"))
WORKING_FILE = Path(os.environ.get("ENIL_JULY_WORKING", DATA / "Rev Dump_Jul26_Working.xlsb"))
PTOC_FILE = Path(os.environ.get("ENIL_JULY_PTOC", DATA / "PTOC.xlsx"))

pytestmark = pytest.mark.skipif(
    not (OBR_FILE and EMSIS_FILE and OBR_FILE.exists() and EMSIS_FILE.exists() and SAP_FILE.exists()
         and WORKING_FILE.exists() and PTOC_FILE.exists()),
    reason="real July data not available",
)

# Stations / IOs where the Hub's figure is not Finance's: amounts Finance adjusted by hand (open point 3).
FREQUENCY_RESIDUALS = {"Jaipur -1 (98.3)": 13944000, "Mysuru - (104.8)": 6979500, "Jaipur -2 (104)": 4980000,
                       "Surat -1 (98.3)": 1813500, "Corporate": 416800}
# 8710020163 matches now that EMSIS's child IO 8750025363 rolls up through PTOC like SAP's orders.
IO_RESIDUALS = {"8011020005": 1813500, "8110001010": 369985, "8110001011": 39518}


@pytest.fixture(scope="module")
def july():
    masters, report = masters_from_working_file(WORKING_FILE)
    stage1 = reconcile_files(OBR_FILE, EMSIS_FILE)
    result = reconcile_stage2(stage1, load_source(SAP_FILE, SAP_REV), masters, ptoc=load_ptoc(PTOC_FILE))
    return result, masters, report


def test_masters_import(july):
    _, masters, report = july
    assert report["frequencies"] == 74 and len(masters.frequencies) >= 74
    assert masters.io_parents == {}  # Parent IOs come from PTOC


def test_parent_io_equals_hers_for_every_order(july):
    # Her rule (child IO types ending 50 / 111, plus 8012) with PTOC gives her Parent IO on all 1,363 orders.
    r, _, _ = july
    hers = read_table(WORKING_FILE, ["Order", "Parent IO"]).frame
    pairs = {_io(o): _io(p) for o, p in zip(hers["Order"], hers["Parent IO"]) if _io(o)}
    assert len(pairs) == 1363
    assert {o: r.io_map.parent(o)[0] for o in pairs} == pairs


def _io(value) -> str:
    return (value or "").strip().removesuffix(".0")


def test_period_totals_and_manual_entries(july):
    r, _, _ = july
    t = r.totals()
    assert r.period == "2026/04"
    assert t["sap_file"]["lines"] == 24611
    assert (t["sap_period"]["lines"], t["sap_period"]["amount_paise"]) == (5587, -23_063_380_501)
    assert (t["sap_manual"]["lines"], t["sap_manual"]["amount_paise"]) == (137, -8147600)
    assert r.controls_ok, [c for c in r.controls if not c.ok]


def test_emsis_side_equals_stage1(july):
    r, _, _ = july
    assert r.totals()["emsis"]["net_paise"] == r.stage1.side_totals("emsis")["included"]["net_paise"]


def test_delhi_is_only_ro_6801(july):
    # With manual (SS) entries left out, Delhi differs only by RO 6801; the station total equals her -534.91.
    r, _, _ = july
    delhi = r.items["frequency"].filter(pl.col("name").str.contains("Delhi"))  # one frequency, P07011
    assert delhi.height == 1 and delhi["gap_paise"][0] == -53491
    assert r.items["order"].filter(pl.col("code") == "RO 6801")["gap_paise"][0] == -53550


def _her_check(sheet: str) -> dict[str, int]:
    """Her pivot check sheet as {row label: difference}. The pivot's header row starts with "Row Labels";
    the difference is its third column (headed "AA" or "ERCU" in her file)."""
    frame = fastexcel.read_excel(str(WORKING_FILE)).load_sheet_by_name(sheet, header_row=None, dtypes="string").to_polars()
    rows = list(frame.iter_rows())
    start = next(i for i, row in enumerate(rows) if row[0] == "Row Labels") + 1
    out = {}
    for row in rows[start:]:
        label = (row[0] or "").strip().removesuffix(".0")
        if label and label.lower() != "grand total":
            out[label] = to_hundredths(row[2])
    return out


def test_frequency_check_matches_finance(july):
    r, _, _ = july
    hers = _her_check("Frequency Check")
    ours = {rec["name"]: rec["gap_paise"] for rec in r.items["frequency"].iter_rows(named=True)}
    exact = [n for n in hers if ours.get(n) == hers[n]]
    within_rupee = [n for n in hers if n in ours and abs(ours[n] - hers[n]) <= 100]
    assert len(exact) >= 66 and len(within_rupee) >= 69
    for name, amount in FREQUENCY_RESIDUALS.items():
        assert abs(ours[name] - hers[name]) == amount, name


def test_io_check_matches_finance(july):
    r, _, _ = july
    hers = _her_check("IO_Level")
    ours = {rec["code"]: rec["gap_paise"] for rec in r.items["io"].iter_rows(named=True)}
    # Her pivot also lists IOs that net to 0 on both sides; the Hub has no item for those, so 0.
    exact = [io for io in hers if ours.get(io, 0) == hers[io]]
    assert len(hers) == 168 and len(exact) == 165
    for io, amount in IO_RESIDUALS.items():
        assert abs(ours.get(io, 0) - hers[io]) == amount, io


def test_rev_dump_final_yellow_columns(july, tmp_path):
    r, masters, _ = july
    out = tmp_path / "Rev Dump Final.xlsx"
    stats = write_rev_dump_final(SAP_FILE, masters, str(out), io_map=r.io_map)
    assert stats["rows"] == 24611
    keys = ["Profit Ctr", "Order"]
    ours = read_table(out, [*keys, *YELLOW]).frame.select(*keys, *YELLOW)
    hers = read_table(WORKING_FILE, [*keys, *YELLOW]).frame.select(*keys, *YELLOW)
    assert ours.height == hers.height == 24611

    def clean(frame):
        return frame.with_columns(pl.all().fill_null("").str.strip_chars().str.replace(r"\.0$", ""))

    # Her sheet holds the same lines re-sorted, and the yellow columns depend only on Profit Ctr and Order,
    # so compare them per (Profit Ctr, Order).
    ours, hers = clean(ours).unique(), clean(hers).unique()
    assert ours.select(keys).unique().height == ours.height  # one set of yellow values per key
    joined = hers.join(ours, on=keys, how="left", suffix="_ours")
    for column in YELLOW:
        bad = joined.filter(pl.col(column) != pl.col(f"{column}_ours").fill_null("<missing>"))
        assert bad.height == 0, f"{column}: {bad.height} keys differ, e.g. {bad.head(3).to_dicts()}"
