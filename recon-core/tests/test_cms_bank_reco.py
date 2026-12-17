"""Bank (cumulative) vs CMS reconciliation. Pure pandas/openpyxl; builds its own sample files."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openpyxl import Workbook  # noqa: E402

from recon_core.bank import cms_reco as reco  # noqa: E402

BANK_HEAD = ["Transaction Date", "Transaction Description", "Transaction Amount", "Debit / Credit",
             "Reference No.", "Value Date", "Transaction Branch", "Running Balance"]
CMS_HEAD = reco.CMS_COLUMNS[:2] + ["type_of_enrty"] + reco.CMS_COLUMNS[3:]


def bank_row(value_date, branch, amount, flag="CR", ref="R1"):
    return ["01-04-2025", "desc", amount, flag, ref, value_date, branch, 0]


def cms_row(value_date, loc, amount, flag="C", entry="E1", **extra):
    row = dict.fromkeys(CMS_HEAD)
    row.update(entry_id=entry, entry_amount=amount, debit_credit_flag=flag, value_date=value_date,
               pickup_location=loc, **extra)
    return [row[h] for h in CMS_HEAD]


def write_xlsx(path, head, rows, preamble=0):
    wb = Workbook()
    ws = wb.active
    for i in range(preamble):
        ws.append([f"Account summary line {i}", "Opening balance", 1234])
    ws.append(head)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def run(tmp_path, bank_rows, cms_rows, config=None, bank_pre=0):
    bd, cd = tmp_path / "bank", tmp_path / "cms"
    bd.mkdir(exist_ok=True)
    cd.mkdir(exist_ok=True)
    write_xlsx(bd / "b.xlsx", BANK_HEAD, bank_rows, preamble=bank_pre)
    write_xlsx(cd / "c.xlsx", CMS_HEAD, cms_rows)
    return reco.run_folders(bd, cd, config)


def row(result, date, loc, flag):
    s = result.summary
    hit = s[(s["Value Date"] == date) & (s["Location"] == loc) & (s["Normalized Flag"] == flag)]
    assert len(hit) == 1, s
    return hit.iloc[0]


def test_multi_city_grouping_sums_per_city(tmp_path):
    bank = [bank_row("02-04-2025", "Mumbai", 100, ref="a"), bank_row("02-04-2025", "Mumbai", 50, ref="b"),
            bank_row("02-04-2025", "Pune", 70), bank_row("02-04-2025", "Chennai", 5)]
    cms = [cms_row("02-04-2025", "MUMBAI", 150, entry="1"), cms_row("02-04-2025", "Pune", 70, entry="2"),
           cms_row("02-04-2025", "Chennai", 6, entry="3")]
    r = run(tmp_path, bank, cms)
    m = row(r, "2025-04-02", "MUMBAI", "CREDIT")
    assert (m["Bank Total"], m["CMS Total"], m["Status"], m["Bank Entry Count"]) == (150, 150, "Matched", 2)
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched"
    c = row(r, "2025-04-02", "CHENNAI", "CREDIT")
    assert c["Status"] == "Amount Mismatch" and c["Variance"] == -1


def test_case_space_and_hyphen_variants_collapse():
    assert reco.normalize_location("  navi   mumbai ") == "NAVI MUMBAI"
    assert reco.normalize_location("Navi-Mumbai") == "NAVI MUMBAI"
    assert reco.normalize_location("NAVI - MUMBAI") == "NAVI MUMBAI"


def test_variants_group_together(tmp_path):
    bank = [bank_row("02-04-2025", " new  delhi", 10), bank_row("02-04-2025", "NEW-DELHI", 5)]
    cms = [cms_row("02-04-2025", "New Delhi ", 15)]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "NEW DELHI", "CREDIT")["Status"] == "Matched"


def test_blank_pickup_location_is_corporate(tmp_path):
    bank = [bank_row("02-04-2025", None, 40), bank_row("02-04-2025", "   ", 10)]
    cms = [cms_row("02-04-2025", None, 30, entry="1"), cms_row("02-04-2025", "  ", 20, entry="2")]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "CORPORATE", "CREDIT")["Status"] == "Matched"
    assert set(r.cms["location"]) == {"CORPORATE"}


def test_debit_and_credit_never_net(tmp_path):
    bank = [bank_row("02-04-2025", "Pune", 100, "CR"), bank_row("02-04-2025", "Pune", 100, "DR")]
    cms = [cms_row("02-04-2025", "Pune", 100, "C", entry="1"), cms_row("02-04-2025", "Pune", 90, "D", entry="2")]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched"
    d = row(r, "2025-04-02", "PUNE", "DEBIT")
    assert d["Status"] == "Amount Mismatch" and d["Variance"] == 10


def test_different_flag_codes_map_to_same_canonical(tmp_path):
    bank = [bank_row("02-04-2025", "Pune", 10, "Credit"), bank_row("02-04-2025", "Pune", 4, "D")]
    cms = [cms_row("02-04-2025", "Pune", 10, "CR", entry="1"), cms_row("02-04-2025", "Pune", 4, "DEBIT", entry="2")]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Bank Raw Flags"] == "Credit"
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["CMS Raw Flags"] == "CR"
    assert (r.summary["Status"] == "Matched").all()


def test_unmapped_flag_is_reported_not_dropped(tmp_path):
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10, "XX")], [cms_row("02-04-2025", "Pune", 10, "C")])
    assert row(r, "2025-04-02", "PUNE", "UNMAPPED")["Bank Total"] == 10
    assert any("UNMAPPED Bank" in w and "'XX'" in w for w in r.warnings)
    assert "Bank UNMAPPED flags" in set(r.diagnostics["Section"])


def test_custom_flag_map():
    cfg = reco.RecoConfig(cms_dc_map={"1": "CREDIT", "2": "DEBIT"})
    flag, raw = reco.normalize_flag("1", cfg.cms_dc_map)
    assert (flag, raw) == ("CREDIT", "1")


@pytest.mark.parametrize("value,expected", [
    ("05-04-2025", "2025-04-05"), ("05/04/2025", "2025-04-05"), ("5-4-2025", "2025-04-05"),
    ("2025-04-05", "2025-04-05"), ("05-Apr-2025", "2025-04-05"), ("05-04-2025 10:30:00", "2025-04-05"),
    (45752, "2025-04-05"), ("45752", "2025-04-05"), (45752.0, "2025-04-05"), ("garbage", None), (None, None),
])
def test_indian_and_serial_dates(value, expected):
    assert reco.parse_date(value) == expected


def test_dates_in_files_agree_across_formats(tmp_path):
    r = run(tmp_path, [bank_row("05/04/2025", "Pune", 10)], [cms_row(45752, "Pune", 10)])
    assert row(r, "2025-04-05", "PUNE", "CREDIT")["Status"] == "Matched"


def test_metadata_rows_above_header(tmp_path):
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10)], [cms_row("02-04-2025", "Pune", 10)], bank_pre=7)
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched"
    assert r.bank["source_row"].iloc[0] == 9  # 7 metadata rows + header + first data row


def test_lock_files_and_csv_and_multiple_files(tmp_path):
    bd, cd = tmp_path / "bank", tmp_path / "cms"
    bd.mkdir()
    cd.mkdir()
    write_xlsx(bd / "a.xlsx", BANK_HEAD, [bank_row("02-04-2025", "Pune", 10)])
    (bd / "~$a.xlsx").write_bytes(b"lock")
    (bd / "b.csv").write_text(",".join(BANK_HEAD) + "\n" + ",".join(
        map(str, bank_row("02-04-2025", "Pune", 5, "CR", "R9"))) + "\n", encoding="utf-8")
    write_xlsx(cd / "c.xlsx", CMS_HEAD, [cms_row("02-04-2025", "Pune", 15)])
    r = reco.run_folders(bd, cd)
    assert sorted(r.bank["source_file"].unique()) == ["a.xlsx", "b.csv"]
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched"


def test_bank_only_and_cms_only(tmp_path):
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10)], [cms_row("03-04-2025", "Pune", 10)])
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Bank Only"
    assert row(r, "2025-04-03", "PUNE", "CREDIT")["Status"] == "CMS Only"
    assert len(r.exceptions) == 2


def test_tolerance_one_paisa(tmp_path):
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10.01)], [cms_row("02-04-2025", "Pune", 10.00)])
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched"
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10.02)], [cms_row("02-04-2025", "Pune", 10.00)])
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Amount Mismatch"


def test_location_alias_and_unmatched_location_diagnostic(tmp_path):
    bank = [bank_row("02-04-2025", "BKC Branch", 10)]
    cms = [cms_row("02-04-2025", "Mumbai", 10)]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "BKC BRANCH", "CREDIT")["Status"] == "Bank Only"
    assert "Locations only in Bank" in set(r.diagnostics["Section"])
    r = run(tmp_path, bank, cms, reco.RecoConfig(location_aliases={"bkc branch": "Mumbai"}))
    assert row(r, "2025-04-02", "MUMBAI", "CREDIT")["Status"] == "Matched"


def test_cms_double_counting_modes(tmp_path):
    bank = [bank_row("02-04-2025", "Pune", 100)]
    cms = [cms_row("02-04-2025", "Pune", 100, entry="7", number_of_instruments=2, instrument_amount=60),
           cms_row("02-04-2025", "Pune", 100, entry="7", number_of_instruments=2, instrument_amount=40)]
    r = run(tmp_path, bank, cms)
    assert row(r, "2025-04-02", "PUNE", "CREDIT")["CMS Total"] == 200
    assert any("DOUBLE COUNTED" in w for w in r.warnings)
    assert "CMS repeated entry_id" in set(r.diagnostics["Section"])
    for mode in ("entry_amount_deduped", "instrument_amount"):
        r = run(tmp_path, bank, cms, reco.RecoConfig(cms_amount_mode=mode))
        assert row(r, "2025-04-02", "PUNE", "CREDIT")["Status"] == "Matched", mode


def test_bad_amount_mode_rejected():
    with pytest.raises(ValueError):
        reco.RecoConfig(cms_amount_mode="nope")


def test_excel_output_sheets(tmp_path):
    from openpyxl import load_workbook
    r = run(tmp_path, [bank_row("02-04-2025", "Pune", 10)], [cms_row("02-04-2025", "Pune", 9)])
    out = reco.write_excel(r, tmp_path / "out.xlsx")
    wb = load_workbook(out)
    assert wb.sheetnames == ["Location_Date_Summary", "Summary_View_Credits", "Exceptions_To_Review", "Location_Period_Summary", "Diagnostics",
                             "Bank_Normalized",
                             "CMS_Normalized"]
    assert [c.value for c in wb["Location_Date_Summary"][1]] == reco.SUMMARY_COLUMNS
    assert wb["Exceptions_To_Review"].max_row == 2
    assert "match_key" in [c.value for c in wb["Bank_Normalized"][1]]


def test_unreadable_file_reported_not_fatal(tmp_path):
    bd, cd = tmp_path / "bank", tmp_path / "cms"
    bd.mkdir()
    cd.mkdir()
    write_xlsx(bd / "a.xlsx", BANK_HEAD, [bank_row("02-04-2025", "Pune", 10)])
    write_xlsx(bd / "junk.xlsx", ["x", "y"], [[1, 2]])
    write_xlsx(cd / "c.xlsx", CMS_HEAD, [cms_row("02-04-2025", "Pune", 10)])
    r = reco.run_folders(bd, cd)
    assert any("junk.xlsx" in w for w in r.warnings)
