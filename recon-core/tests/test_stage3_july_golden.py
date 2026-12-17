"""Golden test for stage 3 on the real July 2026 files: Finance's manual entry trackers vs SAP, and the final
revenue file against Finance's own (Book7). Runs only where the real data exists (never in CI).

Files in ~/ENIL-Data/revenue-reco/2026-07/ (outside the repo): the stage 1 and 2 inputs (see the stage 2 golden
test) and, under stage3/, the four tracker files and Book7.xlsx. The masters are seeded from Adya's working file
(stations) and from Book7 itself (MIS lookups); in real use they come from the previous month's final file.

Book7 differs from the Hub's file only where Finance edited cells by hand (asserted below):
- 64 Rs 0 rows of RO 6379 that Finance moved to its Gaana tab are kept as billing rows (stage 1 doc)
- Other Adjustment on 4 of the 5 USD rows has the opposite sign (Book7 is not consistent; the Hub writes SAP - EMSIS)
- 12 advertiser names, 35 RO names Excel shows as dates, and the seconds of RO 4127's 10 zeroed rows
- the Rs 14,000 provision (9920001820) is in no tracker, so its row has no RO / client details
The Hub's file also has the 8 columns Finance asked for after Revenue (26 Oct 2026); Book7 is compared on its 72.
"""

import os
from pathlib import Path

import fastexcel
import polars as pl
import pytest

from recon_core.revenue.final_revenue import (
    BILLING,
    BOOK7_COLUMNS,
    MANUAL,
    REVERSAL,
    build_final_revenue,
    write_final_revenue,
)
from recon_core.revenue.mis import mis_masters_from_final_file
from recon_core.revenue.ptoc import load_ptoc
from recon_core.revenue.stage1 import reconcile_files
from recon_core.revenue.stage2 import masters_from_working_file, reconcile_stage2
from recon_core.revenue.stage3 import (
    AMOUNT_DIFF,
    DOC_DIFFERS,
    MATCHED,
    ONLY_SAP,
    ONLY_TRACKERS,
    PC_DIFFERS,
    SIGN_REVERSED,
    merged_entries,
    reconcile_stage3,
)
from recon_core.sources.base import load_source
from recon_core.sources.manual_tracker import load_tracker
from recon_core.sources.revenue import SAP_REV

DATA = Path(os.environ.get("ENIL_JULY_DIR", Path.home() / "ENIL-Data/revenue-reco/2026-07"))
OBR_FILE = DATA / "Final OBR for July 2026.xls.xlsb"
EMSIS_FILE = DATA / "Final ZEMSIS119 report for July 2026.xls.xlsb"
SAP_FILE = DATA / "Rev Dump_12.xlsx"
PTOC_FILE = DATA / "PTOC.xlsx"
WORKING_FILE = DATA / "Rev Dump_Jul26_Working.xlsb"
BOOK7 = DATA / "stage3" / "Book7.xlsx"
TRACKERS = sorted(p for p in (DATA / "stage3").glob("*") if p.name != "Book7.xlsx") if (DATA / "stage3").exists() else []

pytestmark = pytest.mark.skipif(
    not all(p.exists() for p in (OBR_FILE, EMSIS_FILE, SAP_FILE, PTOC_FILE, WORKING_FILE, BOOK7)) or len(TRACKERS) < 4,
    reason="real July data not available",
)


@pytest.fixture(scope="module")
def july(tmp_path_factory):
    masters, _ = masters_from_working_file(WORKING_FILE)
    masters, mis_report = mis_masters_from_final_file(BOOK7, base=masters)
    stage1 = reconcile_files(OBR_FILE, EMSIS_FILE)
    stage2 = reconcile_stage2(stage1, load_source(SAP_FILE, SAP_REV), masters, ptoc=load_ptoc(PTOC_FILE))
    stage3 = reconcile_stage3(stage2, [load_tracker(p) for p in TRACKERS])
    final = build_final_revenue(stage3, EMSIS_FILE, masters, start_serial=49151)
    out = tmp_path_factory.mktemp("final") / "final.xlsx"
    write_final_revenue(final, stage3, str(out))
    return stage3, final, out, mis_report


def test_trackers_read(july):
    stage3, *_ = july
    revenue = {t.file_name.split("_")[-1].split(".")[0]: t.revenue.height for t in stage3.trackers}
    assert revenue == {"Manan": 40, "Sudip": 12, "Kunal": 21, "Sudhir": 63}
    assert {t.sheet for t in stage3.trackers} == {"May", "DATA", "Main DATA", "Format"}


def test_manual_entry_reco(july):
    stage3, *_ = july
    assert stage3.controls_ok, [c for c in stage3.controls if not c.ok]
    t = stage3.totals()
    assert (t["sap_manual"]["lines"], t["sap_manual"]["amount_paise"]) == (137, -8147600)
    items = {(r["document_no"], r["profit_center"]): r["status"] for r in stage3.items.iter_rows(named=True)}
    counts = stage3.status_summary()
    assert {k: v["items"] for k, v in counts.items()} == {
        MATCHED: 25, SIGN_REVERSED: 33, PC_DIFFERS: 2, DOC_DIFFERS: 1, AMOUNT_DIFF: 1, ONLY_SAP: 4, ONLY_TRACKERS: 1}
    # 9920001950 and 9920002063 match once 9920002192's 25 lines (filed under them in the tracker) are paired.
    assert items[("9920001950", "P270502600")] == items[("9920002063", "P270502600")] == MATCHED
    assert items[("9920001865", "P290220300")] == PC_DIFFERS  # Kunal's tracker: Bangalore -1 instead of -2
    assert items[("9920001988", "P240110200")] == PC_DIFFERS
    assert items[("9920002192", "P270502600")] == DOC_DIFFERS  # in Sudhir's tracker under 9920001950 / 2063
    for pc in ("P270620100", "P090720100", "P090820100"):  # Orange FM reclass
        assert items[("9920002056", pc)] == ONLY_SAP
    assert items[("9920001820", "P270511300")] == ONLY_SAP  # the Rs 14,000 provision
    assert items[("9920002156", "P270511300")] == AMOUNT_DIFF  # Manan's extra Rs 81,091 line
    assert items[("", "P070110600")] == ONLY_TRACKERS  # Kunal's two lines without a document number


def test_mis_masters_seeded(july):
    *_, report = july
    assert report["conflicts"] == {"frequencies": 0, "stations": 0, "sales_teams": 0, "advertiser_categories": 0}
    assert report["stations"] >= 74 and report["sales_teams"] >= 90


def test_final_revenue_ties_to_book7(july):
    _, final, *_ = july
    assert final.controls_ok, [c for c in final.controls if not c.ok]
    blocks = final.blocks()
    assert blocks[BILLING]["rows"] == 15865 + 64  # + the Rs 0 RO 6379 rows Finance moved to its Gaana tab
    assert (blocks[MANUAL]["rows"], blocks[MANUAL]["revenue_paise"]) == (134, 255426700)
    assert (blocks[REVERSAL]["rows"], blocks[REVERSAL]["revenue_paise"]) == (329, -247279129)
    assert final.total_paise() == 23063333803  # Book7's Revenue total, Rs 23,06,33,338.03
    kinds = {}
    for p in final.proposals:
        kinds.setdefault(p.kind, set()).add(p.order_key or p.profit_center)
    assert kinds["zero_rows"] == {"RO 452", "RO 4127", "RO 3742"}
    assert kinds["other_adjustment"] == {"RO 8242", "RO 8244", "RO 8246", "RO 8248", "RO 8250"}
    assert kinds["reverse_rows"] == {"P270620100", "P090720100", "P090820100"}
    residuals = final.tieout.filter(pl.col("status") != "Ties")
    assert residuals.rows() == [("P07011", "Delhi - (98.3)", 2664655187, 2664708678, -53491, "Residual")]


def _clean(frame: pl.DataFrame) -> pl.DataFrame:
    money = ["Net Amount", "Gross Amount", "Revenue", "Pre-billing ", "Other Adjustment", "Duration", "Seconds",
             "Rate/UOM", "Xcurrency Rate", "Special Discount", "Special Discount Amount"]
    frame = frame.with_columns([pl.col(c).fill_null("").str.strip_chars().str.replace(r"\.0+$", "") for c in frame.columns])
    return frame.with_columns([pl.col(c).cast(pl.Float64, strict=False).round(2).cast(pl.String).fill_null("")
                               for c in money]).drop("Sl.No.")


def test_final_file_equals_book7_cell_by_cell(july):
    _, final, out, _ = july
    ours = fastexcel.read_excel(str(out)).load_sheet(0, dtypes="string").to_polars()
    assert ours.columns[:72] == list(BOOK7_COLUMNS) and len(ours.columns) == 80
    ours = _clean(ours.select(BOOK7_COLUMNS))
    book = _clean(fastexcel.read_excel(str(BOOK7)).load_sheet(0, dtypes="string").to_polars())
    assert ours.columns == book.columns  # the 72 columns of Finance's file, same order
    ours = ours.filter(~((pl.col("Release order") == "6379") & (pl.col("Revenue") == "0.0")))
    assert ours.height == book.height == 16328

    billing = (ours.head(15865), book.head(15865))
    diff = {c: int((billing[0][c] != billing[1][c]).sum()) for c in ours.columns}
    assert {c: n for c, n in diff.items() if n} == {"RO Name": 35, "Adv Name": 12, "Seconds": 10, "Other Adjustment": 4}

    key = ["Profit Center", "GL Account", "Revenue"]
    for start, end, allowed in ((15865, 15999, {"Internal order Desc": 18}), (15999, 16328, {})):
        x = ours.slice(start, end - start).sort(ours.columns).with_columns(pl.int_range(pl.len()).over(key).alias("_n"))
        y = book.slice(start, end - start).sort(ours.columns).with_columns(pl.int_range(pl.len()).over(key).alias("_n"))
        joined = x.join(y, on=[*key, "_n"], how="inner", suffix="_b")
        assert joined.height == end - start
        diff = {c: int((joined[c] != joined[f"{c}_b"]).sum()) for c in ours.columns if c not in key}
        diff = {c: n for c, n in diff.items() if n}
        if start == 15865:  # manual rows: the Rs 14,000 provision row has no tracker details (1 per column)
            diff = {c: n for c, n in diff.items() if not (n == 1 and c not in allowed)}
            diff["Internal order Desc"] = diff.get("Internal order Desc", 0)
        assert diff == allowed


def test_remarks_documents_and_manual_label(july):
    _, final, *_ = july
    fx = {r.values["Release order"]: r.values for r in final.rows if r.block == BILLING and r.values.get("Other Adjustment")}
    assert {ro: v["Remarks"] for ro, v in fx.items()} == {
        8242: "Foreign currency difference (Document - 8030011924)",  # Adya's example
        8244: "Foreign currency difference (Document - 8030011923)",
        8246: "Foreign currency difference (Document - 8030011925)",
        8248: "Foreign currency difference (Document - 8030011926)",
        8250: "Foreign currency difference (Document - 8030011927)",
    }
    labelled = [r for r in final.rows if r.values.get("Manual Entry Tracker") == "Jul'26 Manual Entry"]
    assert {r.block for r in labelled} == {MANUAL, REVERSAL} and len(labelled) == 134 + 329
    assert all(r.values["Document Number"] for r in final.rows if r.block != BILLING)
    billing = [r for r in final.rows if r.block == BILLING]
    with_doc = sum(1 for r in billing if r.values.get("Document Number"))
    with_io = sum(1 for r in billing if r.values.get("IO Mapping (Parent IO)"))
    # Only event orders carry an Internal Order; 514 rows' orders have no SAP system document under their RO / Agr ID
    assert (len(billing), with_doc, with_io) == (15929, 15929 - 514, 1601)


def test_merged_manual_entries(july):
    stage3, *_ = july
    rows = merged_entries(stage3)
    assert len(rows) == 126 + 12 + 39 + 45  # every line of the four trackers, both legs
    assert [r["Sr. No."] for r in rows] == list(range(1, len(rows) + 1))
    revenue = [r for r in rows if r["Revenue line (GL 5)"] == "Yes"]
    assert len(revenue) == 136 and all(r["Reco status"] for r in revenue)
