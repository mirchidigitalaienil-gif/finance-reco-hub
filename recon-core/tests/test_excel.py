import openpyxl

from recon_core.revenue.excel import write_stage1_excel
from recon_core.revenue.stage1 import reconcile_files
from recon_core.testing.synthetic import Row


def test_workbook_sheets_and_values(make_pair, tmp_path):
    obr = [Row(1, 0, "100.00"), Row(2, 0, "300.00"), Row(3, 0, "5", deal_group="Gaana"), Row(0, 0, "7")]
    emsis = [Row(1, 0, "100.00"), Row(2, 0, "250.00")]
    result = reconcile_files(*make_pair(obr, emsis))
    out = tmp_path / "reco.xlsx"
    write_stage1_excel(result, out, run_info={"run_by": "maker1"},
                       reviews={"2&0": {"decision": "Needs fix", "comment": "EMSIS short by 50"}})

    wb = openpyxl.load_workbook(out, read_only=True)
    assert wb.sheetnames == ["Summary", "Reco", "Only in OBR", "Only in EMSIS", "Excluded", "Missing ID"]
    reco = list(wb["Reco"].iter_rows(values_only=True))
    assert reco[1][:8] == ("2&0", 300, 300, 250, 300, 50, 0, "Amount difference")  # exceptions first
    assert reco[1][9:11] == ("Needs fix", "EMSIS short by 50")
    assert len(list(wb["Excluded"].iter_rows())) == 2
    assert len(list(wb["Missing ID"].iter_rows())) == 2
    summary = [r for r in wb["Summary"].iter_rows(values_only=True) if r and r[0]]
    assert any(r[0] == "Run by" and r[1] == "maker1" for r in summary)
    assert all(r[3] == "OK" for r in summary if r[0] and "=" in str(r[0]))
