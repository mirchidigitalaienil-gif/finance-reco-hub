"""Revenue reco stage 2 (Final EMSIS vs SAP Rev Dump) on synthetic files."""

import openpyxl
import pytest
import xlsxwriter

from recon_core.io.xlsx_reader import ReadProblem, read_table
from recon_core.revenue.stage1 import reconcile_files
from recon_core.revenue.ptoc import load_ptoc
from recon_core.revenue.stage2 import (
    DIFFERENCE,
    IO_CHILD_NOT_IN_PTOC,
    IO_OTHER_PARENT,
    LEGACY,
    MATCHED,
    ONLY_EMSIS,
    ONLY_SAP,
    ROUNDING,
    IoMap,
    Masters,
    Stage2Logic,
    decode_pc,
    fiscal_period,
    masters_from_working_file,
    normalise_period,
    order_key,
    reconcile_stage2,
)
from recon_core.revenue.stage2_excel import YELLOW, write_rev_dump_final, write_stage2_excel
from recon_core.sources.base import load_source
from recon_core.sources.revenue import EMSIS, OBR, SAP_REV
from recon_core.testing.synthetic import Row, SapLine, emsis_header, write_ptoc, write_report, write_sap_dump

JUL = "202607"
DELHI, JAIPUR1, JAIPUR2 = "P070110100", "P080110300", "P080120100"  # Delhi radio; Jaipur -1 MAE; Jaipur -2 radio
MASTERS = Masters(frequencies={"P07011": "Delhi -1", "P08011": "Jaipur -1", "P08012": "Jaipur -2"})
PTOC_PAIRS = [("8750020163", "8710020163"), ("8750025363", "8710020200"), ("8012000060", "8011004932"),
              ("8650007777", "8610009999"), ("8650007777", "8610001111"),  # listed under two parents
              ("8000118057", "8011005068")]  # a non-child type that PTOC lists under another parent
PTOC_DESCRIPTIONS = {"8710020163": "DEL_RO6801 EVENT_DEL", "8710020200": "JPR_RO7001 EVENT_JPR"}


def test_profit_centre_decoding():
    assert decode_pc("P290220300") == {"location": "2902", "frequency": "P29022", "vertical": "03"}
    assert decode_pc(" p290220300 ")["frequency"] == "P29022"
    assert decode_pc("") is None and decode_pc("P2902203") is None and decode_pc("X290220300") is None


def test_fiscal_period_and_period_text():
    assert fiscal_period("202604") == "2026/01"
    assert fiscal_period("202607") == "2026/04"
    assert fiscal_period("202703") == "2026/12"
    assert fiscal_period("202701") == "2026/10"
    assert normalise_period("2026/04") == "2026/04"
    assert normalise_period("2026/4") == "2026/04"
    assert normalise_period("2026.004") == "2026/04"
    assert normalise_period("004/2026") == "2026/04"
    assert normalise_period("July") is None and normalise_period(None) is None


def test_order_key_from_header_text():
    assert order_key("EMSIS000006801202604") == ("RO 6801", "EMSIS RO")
    assert order_key("EMSIS00004001204") == ("Agr 40012", "EMSIS Agreement")
    assert order_key("MPING 6801") == ("RO 6801", "MPING")
    assert order_key("Reclass to Delhi") is None and order_key(None) is None


@pytest.mark.parametrize("header", ["Local Crcy Amt", " Amt in loc.cur."])
def test_sap_dump_amount_header_aliases(tmp_path, header):
    path = write_sap_dump(tmp_path / "sap.xlsx", [SapLine(DELHI, "-1,234.50")], amount_header=header, title_rows=2)
    data = load_source(path, SAP_REV)
    assert data.ok and data.frame["amount_paise"].to_list() == [-123450]
    assert "Amt in loc.cur." in read_table(path, SAP_REV.required_headers).frame.columns or header == "Local Crcy Amt"


def test_missing_amount_column_names_the_alternatives(tmp_path):
    path = tmp_path / "bad.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    wb.add_worksheet().write_row(0, 0, ["Year/Month", "Profit Ctr", "Type", "Document Header Text", "DocumentNo", "Order"])
    wb.close()
    with pytest.raises(ReadProblem, match="Local Crcy Amt or Amt in loc.cur."):
        read_table(path, SAP_REV.required_headers)


@pytest.fixture
def july(tmp_path):
    """Stage 1 + SAP dump for July. Differences planted on purpose:
    - RO 6801 Delhi: SAP 535.50 short (Difference on location, frequency, vertical, IO and order)
    - RO 7002 Jaipur -2: billed in EMSIS, nothing in SAP (Only in EMSIS)
    - a manual SS reclass into Delhi (left out of the checks, listed)
    - a Jaipur -1 SAP line 0.40 more than EMSIS (Rounding); EMSIS carries the child IO 8750025363, SAP its
      Parent IO 8710020200 (both roll up through PTOC)
    - a SAP line for a child IO missing from PTOC (8650001010), and one with no profit centre
    - lines of June (2026/03) in the dump (other periods)
    """
    obr = [Row(6801, 0, "10000.00", year_month=JUL), Row(7001, 0, "2000.00", year_month=JUL),
           Row(7002, 0, "300.00", year_month=JUL), Row(7003, 40012, "800.00", year_month=JUL),
           Row(7004, 0, "50.00", year_month=JUL, deal_group="Gaana")]
    emsis = [Row(6801, 0, "10000.00", year_month=JUL, profit_center=DELHI, internal_order="8710020163"),
             Row(7001, 0, "2000.00", year_month=JUL, profit_center=JAIPUR1, internal_order="8750025363"),
             Row(7002, 0, "300.00", year_month=JUL, profit_center=JAIPUR2),
             Row(7003, 40012, "800.00", year_month=JUL, profit_center=JAIPUR2),
             Row(7004, 0, "50.00", year_month=JUL, deal_group="Gaana", profit_center=DELHI)]  # excluded in stage 1
    obr_path = write_report(tmp_path / "obr.xlsx", OBR, obr)
    emsis_path = write_report(tmp_path / "emsis.xlsx", EMSIS, emsis)
    stage1 = reconcile_files(obr_path, emsis_path)
    sap_path = write_sap_dump(tmp_path / "Rev Dump_12.xlsx", [
        SapLine(DELHI, "-6000.00", emsis_header(6801), order="8750020163"),
        SapLine(DELHI, "-3464.50", emsis_header(6801), order="8750020163"),
        SapLine(JAIPUR1, "-2000.40", emsis_header(7001), order="8710020200"),
        SapLine(JAIPUR2, "-800.00", "EMSIS00004001204", order="8650001010"),  # agreement-keyed, child IO not in PTOC
        SapLine(DELHI, "-25000.00", "Reclass Delhi", doc_type="SS", document_no="1900000001", text="reclass"),
        SapLine(JAIPUR1, "25000.00", "Reclass Delhi", doc_type="SS", document_no="1900000001", text="reclass"),
        SapLine(DELHI, "-150.00", "Provision", doc_type="SS", document_no="1900000002"),
        SapLine("", "-1.00", ""),
        SapLine(DELHI, "-999.00", emsis_header(6801, "202603"), period="2026/03"),
    ], amount_header=" Amt in loc.cur.")
    sap = load_source(sap_path, SAP_REV)
    ptoc = load_ptoc(write_ptoc(tmp_path / "PTOC.xlsx", PTOC_PAIRS, PTOC_DESCRIPTIONS))
    return stage1, sap, sap_path, ptoc


def _item(result, param, code):
    rows = result.items[param].filter(result.items[param]["code"] == code).to_dicts()
    assert len(rows) == 1, f"{param} {code}: {rows}"
    return rows[0]


def test_parameters_both_ways(july):
    stage1, sap, _, ptoc = july
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    assert r.period == "2026/04" and r.controls_ok, [c for c in r.controls if not c.ok]
    assert list(r.items) == ["frequency", "vertical", "io", "order"]  # Location is the same as Frequency

    delhi = _item(r, "frequency", "P07011")
    assert delhi["name"] == "Delhi -1" and delhi["status"] == DIFFERENCE and delhi["gap_paise"] == 53550
    assert delhi["needs_decision"] and not delhi["unmapped"]
    jaipur1 = _item(r, "frequency", "P08011")
    assert jaipur1["status"] == ROUNDING and jaipur1["gap_paise"] == -40 and not jaipur1["needs_decision"]
    jaipur2 = _item(r, "frequency", "P08012")
    assert jaipur2["status"] == DIFFERENCE and jaipur2["gap_paise"] == 30000  # RO 7002 never reached SAP
    assert _item(r, "vertical", "01")["name"] == "Radio"
    assert _item(r, "vertical", "03")["status"] == ROUNDING

    # No profit centre: listed, never dropped; within tolerance so no decision.
    blank = _item(r, "frequency", "")
    assert blank["status"] == ONLY_SAP and blank["unmapped"] and not blank["needs_decision"]

    # IO: SAP child order 8750020163 rolls up (PTOC) to Parent IO 8710020163, which is EMSIS's Internal Order.
    io = _item(r, "io", "8710020163")
    assert io["status"] == DIFFERENCE and io["gap_paise"] == 53550 and io["name"] == "DEL_RO6801 EVENT_DEL"
    # EMSIS carries a child IO; it rolls up too, so both sides meet on the Parent IO.
    both = _item(r, "io", "8710020200")
    assert both["status"] == ROUNDING and both["emsis_paise"] == 200000 and both["sap_paise"] == 200040
    missing = _item(r, "io", "8650001010")  # a child IO type that PTOC does not list
    assert missing["status"] == ONLY_SAP and missing["unmapped"]

    # Order level explains it: RO 6801 is 535.50 short, RO 7002 only in EMSIS, the agreement posting matches.
    assert _item(r, "order", "RO 6801")["gap_paise"] == 53550
    assert _item(r, "order", "RO 7002")["status"] == ONLY_EMSIS
    assert _item(r, "order", "Agr 40012")["status"] == MATCHED
    assert not r.items["order"]["needs_decision"].any()


def test_manual_entries_are_left_out_and_listed(july):
    stage1, sap, _, ptoc = july
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    t = r.totals()
    assert t["sap_manual"] == {"lines": 3, "revenue_paise": 15000, "amount_paise": -15000, "entries": 3}
    entries = {(e["document_no"], e["profit_center"]): e for e in r.manual.to_dicts()}
    assert entries[("1900000001", DELHI)]["amount_paise"] == -2500000
    assert entries[("1900000001", JAIPUR1)]["amount_paise"] == 2500000
    # The reclass does not reach the location check: Delhi's gap is only RO 6801's 535.50.
    assert _item(r, "frequency", "P07011")["sap_paise"] == 946450
    # Bridge: EMSIS - differences + manual = SAP revenue for the period.
    assert t["emsis"]["net_paise"] - t["difference_paise"] + t["sap_manual"]["revenue_paise"] == t["sap_period"]["revenue_paise"]


def test_emsis_side_is_stage1_counted_rows(july):
    stage1, sap, _, ptoc = july
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    assert r.totals()["emsis"] == {"rows": 4, "net_paise": 1310000}  # the Gaana row is excluded in stage 1
    assert stage1.side_totals("emsis")["included"]["net_paise"] == 1310000


def test_other_periods_counted_not_compared(july):
    stage1, sap, _, ptoc = july
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    assert r.other_periods == {"2026/03": {"lines": 1, "amount_paise": -99900}}
    assert r.totals()["sap_file"]["lines"] == 9 and r.sap_lines.height == 8


def test_unmapped_codes_and_warnings(july):
    stage1, sap, _, ptoc = july
    r = reconcile_stage2(stage1, sap, Masters(frequencies={"P07011": "Delhi -1"}), ptoc=ptoc)
    assert _item(r, "frequency", "P08011")["unmapped"]
    assert not _item(r, "frequency", "P07011")["unmapped"]
    messages = " ".join(p.message for p in r.problems)
    assert "not in the masters" in messages and "invalid profit centre" in messages
    assert "8650001010" in messages and "missing from this month's PTOC" in messages
    assert "smallest Parent IO number" in messages  # 8650007777 is listed under two parents


def test_without_ptoc_every_order_is_its_own_io(july):
    stage1, sap, _, _ = july
    r = reconcile_stage2(stage1, sap, MASTERS)
    assert any("No PTOC report" in p.message for p in r.problems)
    assert _item(r, "io", "8750020163")["status"] == ONLY_SAP  # not rolled up
    assert _item(r, "io", "8750020163")["unmapped"]  # a child IO type without its parent


def test_manual_is_any_type_but_d1_d2(july, tmp_path):
    stage1, _, _, ptoc = july
    path = write_sap_dump(tmp_path / "types.xlsx", [
        SapLine(DELHI, "-9464.50", emsis_header(6801), doc_type="D1"),
        SapLine(DELHI, "100.00", emsis_header(6801), doc_type="D2"),  # system credit note
        SapLine(DELHI, "-50.00", "Correction", doc_type="SA", document_no="1900000009"),
        SapLine(DELHI, "-25.00", "Reclass", doc_type="SS", document_no="1900000010"),
    ])
    sap = load_source(path, SAP_REV)
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    assert r.totals()["sap_manual"]["lines"] == 2  # SA and SS
    assert r.logic.manual_text(r.masters) == "any Type except D1, D2"
    v2 = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc, logic=Stage2Logic.from_json({"version": 2, "params": ["frequency"]}))
    assert v2.totals()["sap_manual"]["lines"] == 1  # runs made before the rule: SS only
    assert Stage2Logic.from_json(Stage2Logic().to_json()).manual_rule == "not_system"


def test_child_io_rule():
    m = Masters()
    for child in ("8650017512", "8750025363", "8350020146", "8150000001", "8950020041", "8111001038", "8012000060"):
        assert m.is_child_io(child), child
    for parent in ("8610006355", "8710020163", "8011005833", "8110001010", "8300020104", "8900020021", ""):
        assert not m.is_child_io(parent), parent
    custom = Masters.from_json({"child_io_suffixes": ["50"], "child_io_types": []})
    assert custom.is_child_io("8650000001") and not custom.is_child_io("8012000060")
    with pytest.raises(ValueError):
        Masters.from_json({"child_io_types": ["80A2"]})


def test_io_map_flags(july):
    *_, ptoc = july
    io_map = IoMap.for_run(MASTERS, Stage2Logic(), ptoc)
    assert io_map.parent("8750020163") == ("8710020163", "")
    assert io_map.parent("8650007777") == ("8610001111", "")  # smallest of its two parents
    assert io_map.parent("8650001010") == ("8650001010", IO_CHILD_NOT_IN_PTOC)
    assert io_map.parent("8000118057") == ("8000118057", IO_OTHER_PARENT)  # not a child type: kept, but flagged
    assert io_map.parent("8710020163") == ("8710020163", "")
    assert io_map.parent("") == ("", "")


def test_ptoc_reader(tmp_path):
    both = load_ptoc(write_ptoc(tmp_path / "both.xlsx", PTOC_PAIRS, PTOC_DESCRIPTIONS))
    assert both.sheet == "Data" and both.descriptions["8710020163"] == "DEL_RO6801 EVENT_DEL"
    assert both.parents["8650007777"] == "8610001111" and len(both.parents) == 5
    assert any("more than one Parent IO" in p.message for p in both.problems)
    pivot = load_ptoc(write_ptoc(tmp_path / "pivot.xlsx", PTOC_PAIRS[:3], data_sheet=False))
    assert pivot.sheet == "Sheet1" and pivot.parents == dict(PTOC_PAIRS[:3]) and not pivot.descriptions  # Grand Total skipped
    empty = tmp_path / "empty.xlsx"
    wb = xlsxwriter.Workbook(str(empty))
    wb.add_worksheet().write_row(0, 0, ["Child IO Number", "Parent IO number"])
    wb.add_worksheet().write_row(0, 0, ["x"])
    wb.close()
    with pytest.raises(ReadProblem):
        load_ptoc(empty)


def test_earlier_runs_rebuild_with_location_and_the_masters_list(july):
    stage1, sap, _, _ = july
    legacy_masters = Masters(frequencies=MASTERS.frequencies, io_parents={"8750020163": "8710020163"})
    r = reconcile_stage2(stage1, sap, legacy_masters, logic=LEGACY)
    assert list(r.items) == ["location", "frequency", "vertical", "io", "order"] and r.controls_ok
    assert _item(r, "location", "0701")["gap_paise"] == 53550
    assert _item(r, "io", "8710020163")["gap_paise"] == 53550
    assert Stage2Logic.from_json(None) == LEGACY and Stage2Logic.from_json(Stage2Logic().to_json()) == Stage2Logic()


def test_no_lines_for_the_month_is_an_error(july, tmp_path):
    stage1, _, _, _ = july
    path = write_sap_dump(tmp_path / "june.xlsx", [SapLine(DELHI, "-1", period="2026/03")])
    r = reconcile_stage2(stage1, load_source(path, SAP_REV), MASTERS)
    assert any(p.level == "error" and "no lines for 2026/04" in p.message for p in r.problems)


def test_masters_json_round_trip_and_validation():
    data = MASTERS.to_json()
    assert Masters.from_json(data) == MASTERS
    assert Masters.from_json(None).verticals["03"] == "MAE"
    with pytest.raises(ValueError):
        Masters.from_json({"frequencies": {"P07011": 5}})


def test_masters_from_working_file(tmp_path):
    path = tmp_path / "Rev Dump_Jul26_Working.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("Rev Dump_Final")
    ws.write_row(0, 0, ["Profit Ctr", "Order", "Frequency", "Freq Name", "Vertical", "Category", "Parent IO", "AA"])
    ws.write_row(1, 0, [DELHI, 8750020163, "P07011", "Delhi -1", "01", "Radio", 8710020163, "8750"])
    ws.write_row(2, 0, [JAIPUR1, "", "P08011", "Jaipur -1", 3, "MAE", "", ""])
    ws.write_row(3, 0, [JAIPUR1, "8650001010", "P08011", "Jaipur -1", "03", "MAE", "#N/A", "8650"])
    wb.close()
    masters, report = masters_from_working_file(path)
    assert masters.frequencies == {"P07011": "Delhi -1", "P08011": "Jaipur -1"}
    assert masters.io_parents == {}  # Parent IOs come from each month's PTOC, not the working file
    assert masters.verticals["03"] == "MAE" and masters.verticals["26"] == "Digital Platform"
    assert masters.location_names() == {"0701": "Delhi", "0801": "Jaipur"}
    assert report["rows"] == 3 and "io_parents" not in report


def test_reco_workbook_and_rev_dump_final(july, tmp_path):
    stage1, sap, sap_path, ptoc = july
    r = reconcile_stage2(stage1, sap, MASTERS, ptoc=ptoc)
    out = tmp_path / "stage2.xlsx"
    write_stage2_excel(r, str(out), run_info={"run_id": 1}, reviews={"frequency:P07011": {"decision": "Needs fix",
                                                                                          "comment": "RO 6801 short"}})
    wb = openpyxl.load_workbook(out, read_only=True)
    assert wb.sheetnames == ["Summary", "Frequency", "Vertical", "Parent IO", "Manual entries", "By order", "No profit centre"]
    frequency = list(wb["Frequency"].iter_rows(values_only=True))
    assert frequency[0][0].startswith("EMSIS -> SAP") and frequency[0][12].startswith("SAP -> EMSIS")
    delhi = next(row for row in frequency[2:] if row[0] == "P07011")
    assert delhi[6] == pytest.approx(535.50) and delhi[9] == "Needs fix"
    summary = [row for row in wb["Summary"].iter_rows(values_only=True)]
    assert not any(row[3] == "FAILED" for row in summary if row and len(row) > 3)

    final = tmp_path / "Rev Dump Final.xlsx"
    stats = write_rev_dump_final(sap_path, MASTERS, str(final), io_map=r.io_map)
    rows = list(openpyxl.load_workbook(final, read_only=True)["Rev Dump_Final"].iter_rows(values_only=True))
    assert len(rows[0]) == 18 + 6 and rows[0][-6:] == YELLOW
    assert stats == {"rows": 9, "no_profit_centre": 1, "orders_flagged": 1}  # 8650001010: child IO not in PTOC
    first = rows[1]
    assert first[-6:] == ("P07011", "Delhi -1", 1, "Radio", 8710020163, "8750")  # Vertical and Parent IO are numbers, as in her sheet
    assert rows[1][6] == -6000  # the amount column stays a number, as exported
