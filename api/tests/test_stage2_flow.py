"""Stage 2 through the API: upload -> run -> review -> submit -> approve (another person) -> locked -> downloads."""

import io

import openpyxl
import pytest
import xlsxwriter
from sqlalchemy import text

from app.db import get_engine
from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, SapLine, emsis_header, write_ptoc, write_report, write_sap_dump

JUL = "202607"
DELHI, JAIPUR = "P070110100", "P080110300"


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def files(tmp_path):
    obr = [Row(6801, 0, "10000.00", year_month=JUL), Row(7001, 0, "2000.00", year_month=JUL)]
    emsis = [Row(6801, 0, "10000.00", year_month=JUL, profit_center=DELHI, internal_order="8710020163"),
             Row(7001, 0, "2000.00", year_month=JUL, profit_center=JAIPUR)]
    sap = [SapLine(DELHI, "-9464.50", emsis_header(6801), order="8750020163"),
           SapLine(JAIPUR, "-2000.00", emsis_header(7001)),
           SapLine(DELHI, "-100.00", "Reclass", doc_type="SS", document_no="1900000001"),
           SapLine(DELHI, "-5.00", emsis_header(6801, "202603"), period="2026/03")]
    working = tmp_path / "Rev Dump_Jul26_Working.xlsx"
    wb = xlsxwriter.Workbook(str(working))
    ws = wb.add_worksheet("Rev Dump_Final")
    ws.write_row(0, 0, ["Profit Ctr", "Order", "Frequency", "Freq Name", "Vertical", "Category", "Parent IO", "AA"])
    ws.write_row(1, 0, [DELHI, "8750020163", "P07011", "Delhi -1", "01", "Radio", "8710020163", "8750"])
    ws.write_row(2, 0, [JAIPUR, "", "P08011", "Jaipur -1", "03", "MAE", "", ""])
    wb.close()
    return {"obr": write_report(tmp_path / "obr.xlsx", OBR, obr), "emsis": write_report(tmp_path / "emsis.xlsx", EMSIS, emsis),
            "sap": write_sap_dump(tmp_path / "Rev Dump_12.xlsx", sap, amount_header=" Amt in loc.cur."),
            "june_sap": write_sap_dump(tmp_path / "june.xlsx", [SapLine(DELHI, "-1", period="2026/03")]),
            "working": working,
            "ptoc": write_ptoc(tmp_path / "PTOC.xlsx", [("8750020163", "8710020163")],
                               {"8710020163": "DEL_RO6801 EVENT_DEL"})}


@pytest.fixture
def stage2(login, files):
    maker = login("maker1")
    obr, emsis = _upload(maker, "obr", files["obr"]), _upload(maker, "emsis", files["emsis"])
    stage1 = maker.post("/api/revenue/runs", json={"obr_upload_id": obr["id"], "emsis_upload_id": emsis["id"]}).json()
    working = _upload(maker, "stage2_working", files["working"])
    imported = maker.post("/api/revenue/stage2/masters/import", json={"upload_id": working["id"]})
    assert imported.status_code == 200, imported.text
    assert imported.json()["report"]["frequencies"] == 2 and imported.json()["version"] == 2
    sap = _upload(maker, "sap_revenue", files["sap"])
    assert sap["rows"] == 4 and sap["ok"]
    periods = maker.get(f"/api/revenue/stage2/sap-uploads/{sap['id']}/periods").json()
    assert set(periods) == {"2026/03", "2026/04"}
    ptoc = _upload(maker, "ptoc", files["ptoc"])
    assert ptoc["ok"] and ptoc["rows"] == 1
    no_ptoc = maker.post("/api/revenue/stage2/runs", json={"stage1_run_id": stage1["id"], "sap_upload_id": sap["id"]})
    assert no_ptoc.status_code == 422 and "PTOC" in no_ptoc.text
    r = maker.post("/api/revenue/stage2/runs", json={"stage1_run_id": stage1["id"], "sap_upload_id": sap["id"],
                                                      "ptoc_upload_id": ptoc["id"]})
    assert r.status_code == 200, r.text
    return maker, stage1, r.json(), files


def test_run_figures_and_both_directions(stage2):
    maker, stage1, run, _ = stage2
    assert run["period"] == "2026/04" and run["controls_ok"] and run["masters_version"] == 2
    assert run["totals"]["sap_manual"]["lines"] == 1 and run["totals"]["difference_paise"] == 53550
    assert run["params"] == ["frequency", "vertical", "io"]
    assert run["decisions_needed"] == 3 and run["pending_decisions"] == 3  # Delhi on frequency, vertical and IO
    assert run["stage1_state"] == "draft"  # shown live on the page until stage 1 is approved
    assert run["uploads"]["ptoc"]["file_name"] == "PTOC.xlsx" and run["summary"]["logic"]["io_source"] == "ptoc"

    freq = maker.get(f"/api/revenue/stage2/runs/{run['id']}/items", params={"param": "frequency"}).json()
    by_code = {i["code"]: i for i in freq["items"]}
    assert by_code["P07011"]["name"] == "Delhi -1" and by_code["P07011"]["status"] == "Difference"
    assert by_code["P08011"]["status"] == "Matched"
    sap_side = maker.get(f"/api/revenue/stage2/runs/{run['id']}/items", params={"param": "io", "direction": "sap"}).json()
    assert [(i["code"], i["name"]) for i in sap_side["items"]] == [("8710020163", "DEL_RO6801 EVENT_DEL")]

    detail = maker.get(f"/api/revenue/stage2/runs/{run['id']}/item", params={"param": "frequency", "code": "P07011"}).json()
    assert detail["gap_paise"] == 53550 and detail["orders"][0] == {
        "order_key": "RO 6801", "emsis_rows": 1, "emsis_paise": 1000000, "sap_rows": 1, "sap_paise": 946450, "gap_paise": 53550}
    assert detail["manual"]["total"] == 1 and detail["manual"]["amount_paise"] == 10000
    sap_line = detail["sap"]["items"][0]
    assert sap_line["header_text"] == emsis_header(6801)
    assert sap_line["amount_paise"] == 946450 and sap_line["sap_amount_paise"] == -946450  # revenue positive; as in the dump
    assert run["summary"]["files"]["sap"]["file_name"] == "Rev Dump_12.xlsx"

    manual = maker.get(f"/api/revenue/stage2/runs/{run['id']}/manual").json()
    assert manual["total"] == 1 and manual["items"][0]["document_no"] == "1900000001"
    assert len(manual["items"][0]["lines_detail"]) == 1

    listed = maker.get("/api/revenue/stage2/runs", params={"stage1_run_id": stage1["id"]}).json()
    assert [r["id"] for r in listed] == [run["id"]]


def test_review_submit_approve_lock_and_downloads(stage2, login):
    maker, _, run, _ = stage2
    checker = login("checker1")
    base = f"/api/revenue/stage2/runs/{run['id']}"
    blocked = maker.post(f"{base}/submit", json={})
    assert blocked.status_code == 409 and "need a review decision" in blocked.json()["detail"]
    assert maker.put(f"{base}/reviews", json={"param": "order", "code": "RO 6801", "decision": "Accepted"}).status_code == 404
    assert maker.put(f"{base}/reviews", json={"param": "location", "code": "0701", "decision": "Accepted"}).status_code == 404
    for param, code in [("frequency", "P07011"), ("vertical", "01"), ("io", "8710020163")]:
        r = maker.put(f"{base}/reviews", json={"param": param, "code": code, "decision": "Needs fix",
                                              "comment": "RO 6801 short by 535.50 in SAP"})
        assert r.status_code == 200, r.text
    assert maker.get(base).json()["pending_decisions"] == 0

    assert maker.post(f"{base}/submit", json={"comment": "ready"}).json()["state"] == "submitted"
    assert maker.post(f"{base}/approve", json={}).status_code == 403  # maker cannot approve
    assert checker.post(f"{base}/send-back", json={}).status_code == 400  # needs a reason
    assert checker.post(f"{base}/approve", json={"comment": "ok"}).json()["state"] == "approved"
    locked = maker.put(f"{base}/reviews", json={"param": "frequency", "code": "P07011", "decision": "Accepted"})
    assert locked.status_code == 409

    excel = maker.get(f"{base}/excel")
    assert excel.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(excel.content), read_only=True)
    assert {"Summary", "Frequency", "Vertical", "Parent IO", "Manual entries", "By order"} <= set(wb.sheetnames)
    assert "Location" not in wb.sheetnames
    delhi = next(r for r in wb["Frequency"].iter_rows(values_only=True) if r and r[0] == "P07011")
    assert delhi[9] == "Needs fix"

    final = maker.get(f"{base}/rev-dump-final")
    assert final.status_code == 200 and "Rev Dump_Final" in final.headers["content-disposition"]
    rows = list(openpyxl.load_workbook(io.BytesIO(final.content), read_only=True)["Rev Dump_Final"].iter_rows(values_only=True))
    assert len(rows) == 5 and rows[0][-6:] == ("Frequency", "Freq Name", "Vertical", "Category", "Parent IO", "AA")
    assert rows[1][-6:] == ("P07011", "Delhi -1", 1, "Radio", 8710020163, "8750")  # Vertical and Parent IO are numbers, as in her sheet

    with get_engine().connect() as conn:
        actions = [r[0] for r in conn.execute(text("SELECT action FROM audit_log ORDER BY id"))]
    assert {"stage2_masters_imported", "stage2_run_created", "stage2_item_reviewed", "stage2_run_submitted",
            "stage2_run_approved", "stage2_excel_downloaded", "rev_dump_final_downloaded"} <= set(actions)


def test_masters_edit_rights(stage2, login):
    maker, *_ = stage2
    admin = login("admin1")
    current = maker.get("/api/revenue/stage2/masters").json()
    masters = current["active"]["masters"]
    masters["frequencies"]["P29022"] = "Bengaluru -2"
    assert maker.put("/api/revenue/stage2/masters", json={"masters": masters}).status_code == 403
    saved = admin.put("/api/revenue/stage2/masters", json={"masters": masters, "note": "add Bengaluru -2"})
    assert saved.status_code == 200 and saved.json()["version"] == 3 and saved.json()["counts"]["frequencies"] == 3
    bad = admin.put("/api/revenue/stage2/masters", json={"masters": {"frequencies": {"P29022": 7}}})
    assert bad.status_code == 400


def test_dump_without_the_month_is_refused(stage2):
    maker, stage1, _, files = stage2
    june = _upload(maker, "sap_revenue", files["june_sap"])
    ptoc = _upload(maker, "ptoc", files["ptoc"])
    r = maker.post("/api/revenue/stage2/runs", json={"stage1_run_id": stage1["id"], "sap_upload_id": june["id"],
                                                      "ptoc_upload_id": ptoc["id"]})
    assert r.status_code == 422 and "no lines for 2026/04" in str(r.json()["detail"])
