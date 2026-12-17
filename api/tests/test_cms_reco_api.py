"""Bank/SAP vs CMS reconciliation API: every successful run is saved and can be listed, reopened and downloaded."""

import gzip
import io
import json

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select

from recon_core.bank import cms_reco as core

BANK_HEAD = ["Transaction Date", "Transaction Description", "Transaction Amount", "Debit / Credit", "Reference No.",
             "Value Date", "Transaction Branch", "Running Balance"]
SAP_HEAD = ["G/L Account", "Assignment", "Posting Date", "Document Number", "Posting Key", "Amount in Local Currency",
            "G/L Acct Long Text"]


def xlsx(head, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def cms_file(rows):
    head = core.CMS_COLUMNS
    body = []
    for date, loc, amount, flag, entry in rows:
        r = dict.fromkeys(head)
        r.update(entry_id=entry, entry_amount=amount, debit_credit_flag=flag, value_date=date, pickup_location=loc,
                 number_of_instruments=1, instrument_amount=amount)
        body.append([r[h] for h in head])
    return xlsx(head, body)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def post_run(client, mode, cms, other, settings=None):
    files = [("cms_files", ("cms.xlsx", cms, XLSX)), ("other_files", ("other.xlsx", other, XLSX))]
    data = {"mode": mode}
    if settings is not None:
        data["settings"] = json.dumps(settings)
    return client.post("/api/cms-reco/run", data=data, files=files)


def row_counts():
    from app import models
    from app.db import _session_factory
    db = _session_factory()()
    try:
        return {name: db.scalar(select(func.count()).select_from(table))
                for name, table in models.Base.metadata.tables.items()}
    finally:
        db.close()


def test_bank_vs_cms_and_the_run_is_saved(login, data_dir):
    c = login("maker1")
    before = row_counts()
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 100, "Credit", "R1", "02-04-2025", "Pune", 0],
                            ["02-04-2025", "d", 50, "Debit", "R2", "02-04-2025", "Pune", 0]])
    cms = cms_file([("02-04-2025", "Pune", 100, "C", "E1"), ("02-04-2025", "Pune", 40, "D", "E2")])
    r = post_run(c, "bank", cms, bank)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["left_label"] == "Bank" and body["counts"] == {"left_rows": 2, "cms_rows": 2, "groups": 2,
                                                                 "period_groups": 2}
    assert "xlsx_base64" not in body and body["run_id"] and body["created_at"] and body["created_by"] == "Maker1"
    assert body["cms_files"][0]["name"] == "cms.xlsx" and body["date_from"] == "2025-04-02"
    statuses = {(x["Normalized Flag"], x["Status"]) for x in body["summary"]}
    assert statuses == {("CREDIT", "Matched"), ("DEBIT", "Amount Mismatch")}
    assert {x["match_key"] for x in body["left_lines"]} == {"2025-04-02|PUNE|CREDIT", "2025-04-02|PUNE|DEBIT"}
    after = row_counts()
    assert after["cms_runs"] == before["cms_runs"] + 1 and after["audit_log"] == before["audit_log"] + 1
    (folder,) = data_dir.glob(f"cms_runs/{body['run_id']:06d}-*")
    assert (folder / "inputs" / "cms" / "cms.xlsx").is_file() and (folder / "inputs" / "other" / "other.xlsx").is_file()
    with gzip.open(folder / "result.json.gz", "rt") as handle:
        assert json.load(handle)["counts"] == body["counts"]
    wb = load_workbook(io.BytesIO((folder / "report.xlsx").read_bytes()))
    assert "Location_Date_Summary" in wb.sheetnames and "Bank_Normalized" in wb.sheetnames


def test_list_open_and_download_saved_runs(login):
    c = login("maker1")
    assert c.get("/api/cms-reco/runs").json() == []
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 100, "Credit", "R1", "02-04-2025", "Pune", 0],
                            ["03-04-2025", "d", 50, "Debit", "R2", "03-04-2025", "Pune", 0]])
    cms = cms_file([("02-04-2025", "Pune", 100, "C", "E1"), ("03-04-2025", "Pune", 40, "D", "E2")])
    first = post_run(c, "bank", cms, bank).json()
    second = post_run(c, "bank", cms, bank).json()
    rows = c.get("/api/cms-reco/runs").json()
    assert [r["id"] for r in rows] == [second["run_id"], first["run_id"]]  # newest first
    one = rows[1]
    assert one["mode"] == "bank" and one["created_by"] == "Maker1"
    assert (one["date_from"], one["date_to"]) == ("2025-04-02", "2025-04-03")
    assert one["counts"]["by_status"] == {"Matched": 1, "Amount Mismatch": 1}
    assert one["cms_files"][0]["name"] == "cms.xlsx" and len(one["cms_files"][0]["sha256"]) == 64
    detail = c.get(f"/api/cms-reco/runs/{first['run_id']}").json()
    assert detail["summary"] == first["summary"] and detail["left_lines"] == first["left_lines"]
    assert detail["run_id"] == first["run_id"] and detail["created_by"] == "Maker1"
    xl = c.get(f"/api/cms-reco/runs/{first['run_id']}/excel")
    assert xl.status_code == 200 and "Bank_vs_CMS_reco" in xl.headers["content-disposition"]
    assert "Location_Date_Summary" in load_workbook(io.BytesIO(xl.content)).sheetnames
    assert c.get("/api/cms-reco/runs/9999").status_code == 404
    assert c.get("/api/cms-reco/runs/9999/excel").status_code == 404


def test_checker_can_read_but_not_run(login, client):
    maker = login("maker1")
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 1, "Credit", "R1", "02-04-2025", "Pune", 0]])
    run_id = post_run(maker, "bank", cms_file([("02-04-2025", "Pune", 1, "C", "E1")]), bank).json()["run_id"]
    assert login("checker1").get(f"/api/cms-reco/runs/{run_id}").status_code == 200
    assert post_run(login("checker1"), "bank", b"x", bank).status_code == 403


def test_a_failed_run_saves_nothing(login, data_dir):
    c = login("maker1")
    before = row_counts()
    files_before = sorted(p.name for p in data_dir.rglob("*"))
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 1, "Credit", "R1", "02-04-2025", "Pune", 0]])
    assert post_run(c, "bank", b"not a spreadsheet", bank).status_code == 422
    assert row_counts() == before and sorted(p.name for p in data_dir.rglob("*")) == files_before


def test_a_failed_save_leaves_no_row_or_folder(login, data_dir, monkeypatch):
    c = login("maker1")
    before = row_counts()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("app.services.cms_reco.shutil.copytree", boom)
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 1, "Credit", "R1", "02-04-2025", "Pune", 0]])
    folders_before = set(data_dir.glob("cms_runs/*"))
    with pytest.raises(OSError):
        post_run(c, "bank", cms_file([("02-04-2025", "Pune", 1, "C", "E1")]), bank)
    assert row_counts() == before and set(data_dir.glob("cms_runs/*")) == folders_before


def test_temp_directory_is_removed(login, monkeypatch):
    import tempfile
    seen = []
    real = tempfile.TemporaryDirectory

    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen.append(self.name)

    monkeypatch.setattr("app.services.cms_reco.tempfile.TemporaryDirectory", Spy)
    c = login("maker1")
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 1, "Credit", "R1", "02-04-2025", "Pune", 0]])
    assert post_run(c, "bank", cms_file([("02-04-2025", "Pune", 1, "C", "E1")]), bank).status_code == 200
    bad = post_run(c, "bank", b"not a spreadsheet", bank)
    assert bad.status_code == 422
    import os
    assert len(seen) == 2 and not any(os.path.exists(p) for p in seen)


def test_sap_mode_with_sheet_filter_and_settings(login):
    c = login("maker1")
    wb = Workbook()
    ws = wb.active
    ws.title = "CMS DATA"
    ws.append(SAP_HEAD)
    ws.append([1, "A", "11/14/2026", "D1", 40, 100, "HDFC CMS KOLKATA"])
    other = wb.create_sheet("OTHER")
    other.append(SAP_HEAD)
    other.append([1, "A", "11/14/2026", "D9", 40, 999, "HDFC CMS GOA"])
    out = io.BytesIO()
    wb.save(out)
    cms = cms_file([("11/14/2026", "Calcutta", 100, "C", "E1")])
    r = post_run(c, "sap", cms, out.getvalue(), {"sap_sheets": ["CMS DATA"], "location_aliases": {"Calcutta": "Kolkata"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["left_label"] == "SAP" and body["counts"]["left_rows"] == 1
    assert [x["Status"] for x in body["summary"]] == ["Matched"]
    assert "SAP Total" in body["summary_columns"]


@pytest.mark.parametrize("settings", [{"cms_amount_mode": "nope"}, {"bank_dc_map": {"X": "SIDEWAYS"}},
                                      {"date_order": "ABC"}, {"sap_sheets": "CMS DATA"}])
def test_bad_settings_rejected(login, settings):
    c = login("maker1")
    bank = xlsx(BANK_HEAD, [["02-04-2025", "d", 1, "Credit", "R1", "02-04-2025", "Pune", 0]])
    assert post_run(c, "bank", cms_file([("02-04-2025", "Pune", 1, "C", "E1")]), bank, settings).status_code == 422


def test_rejects_wrong_file_type_and_needs_login(login, client):
    c = login("maker1")
    r = c.post("/api/cms-reco/run", data={"mode": "bank"},
               files=[("cms_files", ("x.exe", b"MZ", "application/octet-stream")),
                      ("other_files", ("y.xlsx", b"x", XLSX))])
    assert r.status_code == 422 and "only .xlsx" in r.json()["detail"]
    assert client.get("/api/cms-reco/defaults").status_code == 401


def test_defaults(login):
    d = login("maker1").get("/api/cms-reco/defaults").json()
    assert d["cms_amount_modes"] == list(core.CMS_AMOUNT_MODES) and d["sap_pk_map"] == {"40": "CREDIT", "50": "DEBIT"}
