import pytest
import xlsxwriter

from recon_core.io.xlsx_reader import EXCEL_ROW, ReadProblem, read_table
from recon_core.sources.base import load_source
from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, write_report


def test_finds_header_below_title_lines(tmp_path):
    path = write_report(tmp_path / "obr.xlsx", OBR, [Row(5171, 0, "6750")], title_rows=3)
    data = load_source(path, OBR)
    assert data.frame.height == 1
    assert data.frame["excel_row"][0] == 5  # 3 title lines + header + first data row
    assert data.frame["ro"][0] == 5171
    assert data.frame["net_paise"][0] == 675000


def test_duplicate_headers_are_kept_apart(tmp_path):
    path = write_report(tmp_path / "emsis.xlsx", EMSIS, [Row(1, 0, "10")],
                        extra_headers=("Sales person", "Sales person"))
    table = read_table(path, EMSIS.required_headers)
    assert len(table.frame.columns) == len(set(table.frame.columns))


def test_missing_column_is_named(tmp_path):
    path = tmp_path / "bad.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    wb.add_worksheet().write_row(0, 0, ["Release Order", "Agr ID", "Something else"])
    wb.close()
    with pytest.raises(ReadProblem, match="Net Amount"):
        read_table(path, OBR.required_headers)


def test_unreadable_amount_is_an_error_with_row_number(tmp_path):
    path = write_report(tmp_path / "obr.xlsx", OBR, [Row(1, 0, "10"), Row(2, 0, "ten rupees")])
    data = load_source(path, OBR)
    assert not data.ok
    assert "row 3" in data.problems[0].message


def test_csv_is_supported(tmp_path):
    path = tmp_path / "obr.csv"
    headers = OBR.required_headers
    path.write_text(",".join(headers) + "\n" + ",".join(["7", "0", "99.5", "10", "202606", "Airtime", "55106000", "5039"]) + "\n")
    table = read_table(path, headers)
    assert table.frame[EXCEL_ROW][0] == 2
    assert load_source(path, OBR).frame["net_paise"][0] == 9950


def test_unsupported_type(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    with pytest.raises(ReadProblem, match="unsupported"):
        read_table(path, ["A"])
