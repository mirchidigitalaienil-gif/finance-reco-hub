"""Revenue reco stage 3 (manual entry trackers vs SAP, and the final revenue file) on synthetic files."""

import openpyxl
import pytest

from recon_core.io.xlsx_reader import ReadProblem
from recon_core.revenue.final_revenue import (
    BILLING,
    BOOK7_COLUMNS,
    FINAL_COLUMNS,
    MANUAL,
    OTHER_ADJUSTMENT,
    REVERSAL,
    REVERSE_ROWS,
    ZERO_ROWS,
    build_final_revenue,
    manual_entry_label,
    write_final_revenue,
    write_manual_entries,
)
from recon_core.revenue.mis import mis_values, station_for
from recon_core.revenue.ptoc import load_ptoc
from recon_core.revenue.stage1 import reconcile_files
from recon_core.revenue.stage2 import Masters, reconcile_stage2
from recon_core.revenue.stage3 import (
    AMOUNT_DIFF,
    DOC_DIFFERS,
    MATCHED,
    ONLY_SAP,
    ONLY_TRACKERS,
    PC_DIFFERS,
    MERGED_COLUMNS,
    SIGN_REVERSED,
    merged_entries,
    reconcile_stage3,
)
from recon_core.sources.base import load_source
from recon_core.sources.manual_tracker import load_tracker
from recon_core.sources.revenue import EMSIS, OBR, SAP_REV
from recon_core.testing.synthetic import (
    Row,
    SapLine,
    TrackerLine,
    emsis_header,
    write_ptoc,
    write_report,
    write_sap_dump,
    write_tracker,
)

JUL = "202607"
DELHI, JAIPUR1, JAIPUR2, NAGPUR2, CORP = "P070110100", "P080110300", "P080120100", "P270620100", "P270502600"
MASTERS = Masters(
    frequencies={"P07011": "Delhi - (98.3)", "P08011": "Jaipur -1 (98.3)", "P08012": "Jaipur -2 (104)",
                 "P27062": "Nagpur -2 (91.9)", "P27050": "Corporate", "P24011": "Ahmedabad -1 (98.3)"},
    station_attrs={"Delhi - (98.3)": {"sl_no": "7", "classification": "Existing", "top": "Top 8 - Frequencies"},
                   "Mumbai - (98.3)": {"sl_no": "16", "classification": "Existing", "top": "Top 8 - Frequencies"}},
    sales_team_stations={"MUMBAI MIRCHI 98.3 FCT": "Mumbai - (98.3)", "NOIDA MIRCHI 98.3 FCT": "Delhi - (98.3)"},
    final_categories={"Banks": "BFI", "School": "Education"},
    final_category_overrides={"School|150000001": "Govt.Dept."},
)


@pytest.fixture
def july(tmp_path):
    """One month built to exercise every rule:
    - RO 6801 Delhi: billed and posted alike
    - RO 7001 Jaipur -1, billed in USD: SAP booked Rs 50 more (exchange rate) -> Other Adjustment
    - RO 7002 Jaipur -2: a Brand Placement row (Net from ER Net) SAP never booked -> zeroed; its revenue comes
      through a manual consumption entry
    - Nagpur -2: SAP takes Rs 1,500 off the station (a reclass with no tracker line): RO 7100 + 7101 are reversed,
      the Rs 3,000 agreement deal RO 7102 is kept
    - manual entries: sign reversed, matched, PC differs (M-Ping reclass, to Other Adjustment), document differs,
      only in SAP, only in trackers, and a line duplicated in two files
    """
    emsis_rows = [
        Row(6801, 0, "10000.00", year_month=JUL, profit_center=DELHI),
        Row(7001, 0, "2000.00", year_month=JUL, profit_center=JAIPUR1, currency="USD"),
        Row(7002, 0, "0", year_month=JUL, profit_center=JAIPUR2, comm_type="Brand Placement on Radio", er_net="300.00"),
        Row(7100, 0, "1000.00", year_month=JUL, profit_center=NAGPUR2),
        Row(7101, 0, "500.00", year_month=JUL, profit_center=NAGPUR2),
        Row(7102, 42343, "3000.00", year_month=JUL, profit_center=NAGPUR2),
    ]
    obr = [Row(r.ro, r.agr, r.net, year_month=JUL, comm_type=r.comm_type, er_net=r.er_net) for r in emsis_rows]
    obr_path = write_report(tmp_path / "obr.xlsx", OBR, obr)
    emsis_path = write_report(tmp_path / "emsis.xlsx", EMSIS, emsis_rows)
    stage1 = reconcile_files(obr_path, emsis_path)
    sap = load_source(write_sap_dump(tmp_path / "Rev Dump.xlsx", [
        SapLine(DELHI, "-10000.00", emsis_header(6801)),
        SapLine(JAIPUR1, "-2050.00", emsis_header(7001), document_no="8030011924"),
        SapLine(NAGPUR2, "-1000.00", emsis_header(7100)),
        SapLine(NAGPUR2, "-500.00", emsis_header(7101)),
        SapLine(NAGPUR2, "-3000.00", emsis_header(7102)),
        # manual entries (Type not D1/D2)
        SapLine("P070110600", "-2000.00", "Prebill", doc_type="SS", document_no="1900000001", account="57606500"),
        SapLine(JAIPUR2, "-300.00", "Consumption", doc_type="SS", document_no="1900000002", account="55106000",
                order="8750000001"),
        SapLine("P240110200", "100.00", "M-PING RECLASS", doc_type="SS", document_no="1900000003", account="55109840"),
        SapLine(CORP, "-100.00", "M-PING RECLASS", doc_type="SS", document_no="1900000003", account="55109840"),
        SapLine(CORP, "-475.00", "Influencer accrual", doc_type="SA", document_no="1900000005", account="56002009"),
        SapLine("P270511300", "-140.00", "Provision", doc_type="SS", document_no="1900000004", account="55106000"),
        SapLine(NAGPUR2, "1500.00", "REVENUE RE_CLASS", doc_type="SS", document_no="1900000007", account="57604500",
                text="Orange FM rev reclass"),
    ]), SAP_REV)
    stage2 = reconcile_stage2(stage1, sap, MASTERS, ptoc=load_ptoc(write_ptoc(tmp_path / "PTOC.xlsx", [("8750000001", "8710000001")])))
    t1 = write_tracker(tmp_path / "Prebilling_Kunal.xlsx", [
        TrackerLine("1900000001", "P070110600", "57606500", "2000", client="ACME LTD", release_order="6261",
                    b_basis="MUMBAI MIRCHI 98.3", ro_category="Banks"),  # sign reversed
        TrackerLine("1900000001", "P070110600", "24000601", "-2000"),  # balance-sheet leg: not compared
        TrackerLine("1900000002", JAIPUR2, "55106000", "-300", comm_type="Brand Placement"),  # matched
        TrackerLine("1900000099", DELHI, "55106000", "-77"),  # not in SAP
    ], sheet="Main DATA", repeat_header_at=2)
    t2 = write_tracker(tmp_path / "Mping_Sudip.xlsx", [
        TrackerLine("1900000003", "P040110200", "55109840", "100", entry_type="Mping Re-class"),  # PC differs
        TrackerLine("1900000003", CORP, "55109840", "-100", entry_type="Mping Re-class"),
        TrackerLine("1900000006", CORP, "56002009", "-475", entry_type="REVENUE ACCRUAL"),  # document differs
        TrackerLine("1900000099", DELHI, "55106000", "-77"),  # duplicate of Kunal's line
    ], sheet="DATA")
    trackers = [load_tracker(t1), load_tracker(t2)]
    return stage2, trackers, emsis_path


def _item(result, doc, pc):
    rows = result.items.filter((result.items["document_no"] == doc) & (result.items["profit_center"] == pc)).to_dicts()
    assert len(rows) == 1, (doc, pc, rows)
    return rows[0]


def test_tracker_reader_finds_the_template_sheet(july):
    _, trackers, _ = july
    kunal, sudip = trackers
    assert kunal.sheet == "Main DATA" and sudip.sheet == "DATA"  # the pivot sheet before it is skipped
    assert kunal.skipped == 1  # the header pasted again inside the data
    assert kunal.revenue.height == 3 and kunal.lines.height == 4  # GL 24000601 is the other leg
    assert kunal.lines["document_no"].to_list()[0] == "1900000001"


def test_tracker_without_the_template_is_refused(tmp_path):
    import xlsxwriter
    path = tmp_path / "other.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    wb.add_worksheet().write_row(0, 0, ["Document No", "Amount"])
    wb.close()
    with pytest.raises(ReadProblem, match="Profit Center"):
        load_tracker(path)


def test_manual_entry_statuses(july):
    stage2, trackers, _ = july
    r = reconcile_stage3(stage2, trackers)
    assert r.controls_ok, [c for c in r.controls if not c.ok]
    assert r.totals()["sap_manual"]["lines"] == 7  # SS and SA: any Type but D1/D2
    assert _item(r, "1900000001", "P070110600")["status"] == SIGN_REVERSED
    assert _item(r, "1900000002", JAIPUR2)["status"] == MATCHED
    pc = _item(r, "1900000003", "P240110200")
    assert pc["status"] == PC_DIFFERS and pc["tracker_pcs"] == ["P040110200"] and pc["needs_decision"]
    assert _item(r, "1900000003", CORP)["status"] == MATCHED
    doc = _item(r, "1900000005", CORP)
    assert doc["status"] == DOC_DIFFERS and doc["tracker_docs"] == ["1900000006"]
    assert _item(r, "1900000004", "P270511300")["status"] == ONLY_SAP
    assert _item(r, "1900000007", NAGPUR2)["status"] == ONLY_SAP
    only = _item(r, "1900000099", DELHI)
    assert only["status"] == ONLY_TRACKERS and only["duplicate"] and only["tracker_lines"] == 2
    assert any("more than one file" in p.message for p in r.problems)


def test_amount_difference(july, tmp_path):
    stage2, trackers, _ = july
    extra = load_tracker(write_tracker(tmp_path / "extra.xlsx", [TrackerLine("1900000004", "P270511300", "55106000", "-90")]))
    r = reconcile_stage3(stage2, [*trackers, extra])
    item = _item(r, "1900000004", "P270511300")
    assert item["status"] == AMOUNT_DIFF and item["gap_paise"] == -5000  # SAP -140 vs tracker -90


def test_final_revenue_file(july, tmp_path):
    stage2, trackers, emsis_path = july
    s3 = reconcile_stage3(stage2, trackers)
    final = build_final_revenue(s3, emsis_path, MASTERS, start_serial=49151)
    assert final.controls_ok, [c for c in final.controls if not c.ok]
    kinds = {p.kind: p for p in final.proposals}
    assert kinds[OTHER_ADJUSTMENT].order_key == "RO 7001" and kinds[OTHER_ADJUSTMENT].amount_paise == 5000
    assert kinds[ZERO_ROWS].order_key == "RO 7002" and kinds[ZERO_ROWS].amount_paise == -30000
    reclass = kinds[REVERSE_ROWS]
    assert reclass.document_no == "1900000007" and reclass.amount_paise == -150000 and len(reclass.rows) == 2

    blocks = final.blocks()
    assert blocks[BILLING]["rows"] == 6 and blocks[REVERSAL]["rows"] == 2
    assert blocks[MANUAL]["rows"] == 6  # 7 SAP manual lines, the reclass is shown as reversals
    # Every station equals SAP: the final file is SAP's revenue, split into billing and manual rows.
    assert (final.tieout["diff_paise"] == 0).all()
    assert final.total_paise() == int(stage2.sap_lines["sap_paise"].sum())

    serials = [r.values["Sl.No."] for r in final.rows]
    assert serials == list(range(49151, 49151 + len(final.rows)))  # the year-to-date numbering continues
    manual = {r.values["Profit Center"]: r for r in final.rows if r.block == MANUAL}
    prebill = manual["P070110600"].values
    assert prebill["Pre-billing "] == 2000.0 and prebill["Revenue"] == 2000.0  # SAP's sign, not the tracker's
    assert prebill["Adv Name"] == "ACME LTD" and prebill["Release order"] == 6261
    assert prebill["B-Basis"] == "Mumbai - (98.3)" and prebill["Final Category"] == "BFI"  # channel name -> station
    mping = manual["P240110200"].values
    assert mping["Other Adjustment"] == -100.0 and "Pre-billing " not in mping  # reclass type -> Other Adjustment
    zeroed = [r for r in final.rows if r.block == BILLING and r.values["Release order"] == 7002][0]
    assert zeroed.revenue_paise == 0 and zeroed.values["Net Amount"] == 300.0
    reversed_rows = [r for r in final.rows if r.block == REVERSAL]
    assert sorted(r.values["Release order"] for r in reversed_rows) == [7100, 7101]
    assert all(r.values["Seconds"] == 0 for r in reversed_rows)

    # The columns after Revenue (Finance, 26 Oct 2026)
    fx_row = [r for r in final.rows if r.block == BILLING and r.values["Release order"] == 7001][0].values
    assert fx_row["Remarks"] == "Foreign currency difference (Document - 8030011924)"
    assert fx_row["Document Number"] == 8030011924 and "Manual Entry Tracker" not in fx_row
    assert zeroed.values["Remarks"].startswith("Not booked in SAP")
    assert all(r.values["Manual Entry Tracker"] == "Jul'26 Manual Entry" for r in final.rows if r.block != BILLING)
    assert manual_entry_label("202609") == "Sep'26 Manual Entry"
    consumption = manual[JAIPUR2].values
    assert consumption["Document Number"] == 1900000002
    assert consumption["IO Mapping (Parent IO)"] == 8710000001  # child IO -> its Parent IO from the PTOC
    assert all(r.values["Remarks"] == "Station reclass reversal (Document - 1900000007)"
               and r.values["Document Number"] == 1900000007 for r in reversed_rows)
    assert all(not r.values.get(c) for r in final.rows
               for c in ("GC/Non GC", "SB/PT/Nu/Inter/Exter", "Classification New", "Central/State Govt"))

    out = tmp_path / "final.xlsx"
    stats = write_final_revenue(final, s3, str(out), {"Run": 1})
    wb = openpyxl.load_workbook(out, read_only=True)
    assert wb.sheetnames == ["Final revenue Jul 2026", "Manual entries Jul'26", "Adjustments", "Manual entry reco",
                             "Station tie-out", "Notes"]
    head = next(wb["Final revenue Jul 2026"].iter_rows(values_only=True))
    assert head == FINAL_COLUMNS and len(head) == 80 and head[:72] == BOOK7_COLUMNS
    assert head[72:] == ("Remarks", "GC/Non GC", "SB/PT/Nu/Inter/Exter", "Classification New", "Central/State Govt",
                         "Document Number", "IO Mapping (Parent IO)", "Manual Entry Tracker")
    assert stats["rows"] == 14


def test_foreign_currency_true_up_in_any_station(july):
    """Finance: every order billed in a currency other than INR takes SAP's number, whatever the station's gap."""
    stage2, trackers, emsis_path = july
    loose = reconcile_stage2(stage2.stage1, stage2.sap, MASTERS, tolerance_paise=1_000_000)  # no station flagged
    assert not loose.items["frequency"]["needs_decision"].any()
    s3 = reconcile_stage3(loose, trackers)
    fx = [p for p in build_final_revenue(s3, emsis_path, MASTERS, 1).proposals if p.kind == OTHER_ADJUSTMENT]
    assert [(p.order_key, p.document_no, p.amount_paise) for p in fx] == [("RO 7001", "8030011924", 5000)]


def test_merged_manual_entries(july, tmp_path):
    stage2, trackers, _ = july
    s3 = reconcile_stage3(stage2, trackers)
    rows = merged_entries(s3)
    # Every line of both files, both legs, the repeated header row left out
    assert len(rows) == 8 and [r["Sr. No."] for r in rows] == list(range(1, 9))
    assert [r["File"] for r in rows] == [trackers[0].file_name] * 4 + [trackers[1].file_name] * 4
    leg = rows[1]
    assert leg["GL Code"] == "24000601" and leg["Amount"] == -2000.0 and leg["Revenue line (GL 5)"] == "No"
    assert leg["Reco status"] == ""
    assert rows[0]["Amount"] == 2000.0 and rows[0]["Reco status"] == SIGN_REVERSED  # as typed, status from the reco
    assert rows[2]["Reco status"] == MATCHED and rows[4]["Reco status"] == PC_DIFFERS

    out = tmp_path / "merged.xlsx"
    assert write_manual_entries(s3, str(out)) == {"lines": 8, "files": 2}
    ws = openpyxl.load_workbook(out, read_only=True)["Manual entries Jul'26"]
    sheet = list(ws.iter_rows(values_only=True))
    assert sheet[0] == MERGED_COLUMNS and len(MERGED_COLUMNS) == 34 and sheet[0][:2] == ("Sr. No.", "Region")
    assert sheet[0][29] == "Commercial type ID" and len(sheet) == 9
    assert sheet[1][13] == 57606500 and sheet[1][15] == 1900000001  # GL Code, Document No as numbers


def test_rejected_proposals(july):
    stage2, trackers, emsis_path = july
    s3 = reconcile_stage3(stage2, trackers)
    ids = {p.kind: p.id for p in build_final_revenue(s3, emsis_path, MASTERS, 1).proposals}
    final = build_final_revenue(s3, emsis_path, MASTERS, 1, decisions={i: False for i in ids.values()})
    assert final.controls_ok
    assert final.blocks().get(REVERSAL) is None
    assert final.blocks()[MANUAL]["rows"] == 7  # a rejected reclass falls back to one manual row
    # Rejected true-ups leave the billed amounts: Jaipur -1 and -2 then differ from SAP and show as residuals.
    residual = set(final.tieout.filter(final.tieout["status"] == "Residual")["frequency"].to_list())
    assert residual == {"P08011", "P08012"}


def test_reclass_with_no_matching_rows_falls_back(july, tmp_path):
    stage2, trackers, emsis_path = july
    sap = load_source(write_sap_dump(tmp_path / "odd.xlsx", [
        SapLine(NAGPUR2, "-1000.00", emsis_header(7100)), SapLine(NAGPUR2, "-500.00", emsis_header(7101)),
        SapLine(NAGPUR2, "-3000.00", emsis_header(7102)),
        SapLine(NAGPUR2, "1234.00", "REVENUE RE_CLASS", doc_type="SS", document_no="1900000008"),
    ]), SAP_REV)
    s2 = reconcile_stage2(stage2.stage1, sap, MASTERS, ptoc=None)
    final = build_final_revenue(reconcile_stage3(s2, trackers), emsis_path, MASTERS, 1)
    assert not [p for p in final.proposals if p.kind == REVERSE_ROWS]
    assert any("no set of billing rows" in p.message for p in final.problems)


def test_mis_values_and_station_names():
    v = mis_values(MASTERS, "P070110100", "NOIDA MIRCHI 98.3 FCT", "School", "150000001")
    assert v["Frequency Code"] == "P07011" and v["A-Basis"] == "Delhi - (98.3)" and v["A Sl.No."] == 7
    assert v["Vertical Code"] == 1 and v["Segment"] == "Radio" and v["B-Basis"] == "Delhi - (98.3)"
    assert v["Classification-B"] == "Existing" and v["Final Category"] == "Govt.Dept."  # advertiser override
    assert mis_values(MASTERS, "P070110100", None, "School", "999")["Final Category"] == "Education"
    assert station_for(MASTERS, "MUMBAI MIRCHI 98.3") == "Mumbai - (98.3)"
    assert station_for(MASTERS, "Mumbai - (98.3)") == "Mumbai - (98.3)"
    assert station_for(MASTERS, "UNKNOWN FM") is None
    assert mis_values(MASTERS, "", None, None, None)["Frequency Code"] is None
