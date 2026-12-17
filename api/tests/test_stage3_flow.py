"""Stage 3 through the API: trackers -> run on a stage 2 run -> decisions -> submit -> approve -> locked -> final file."""

import io

import openpyxl
import pytest
from sqlalchemy import text

from app.db import get_engine
from recon_core.sources.revenue import EMSIS, OBR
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
DELHI, JAIPUR2, NAGPUR2 = "P070110100", "P080120100", "P270620100"


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def stage3(login, tmp_path):
    maker = login("maker1")
    rows = [Row(6801, 0, "10000.00", year_month=JUL, profit_center=DELHI),
            Row(7002, 0, "0", year_month=JUL, profit_center=JAIPUR2, comm_type="Brand Placement on Radio", er_net="300.00"),
            Row(7100, 0, "1000.00", year_month=JUL, profit_center=NAGPUR2),
            Row(7102, 42343, "3000.00", year_month=JUL, profit_center=NAGPUR2)]
    obr = [Row(r.ro, r.agr, r.net, year_month=JUL, comm_type=r.comm_type, er_net=r.er_net) for r in rows]
    o = _upload(maker, "obr", write_report(tmp_path / "obr.xlsx", OBR, obr))
    e = _upload(maker, "emsis", write_report(tmp_path / "emsis.xlsx", EMSIS, rows))
    stage1 = maker.post("/api/revenue/runs", json={"obr_upload_id": o["id"], "emsis_upload_id": e["id"]}).json()
    sap = _upload(maker, "sap_revenue", write_sap_dump(tmp_path / "Rev Dump.xlsx", [
        SapLine(DELHI, "-10000.00", emsis_header(6801)),
        SapLine(NAGPUR2, "-1000.00", emsis_header(7100)), SapLine(NAGPUR2, "-3000.00", emsis_header(7102)),
        SapLine("P070110600", "-2000.00", "Prebill", doc_type="SS", document_no="1900000001", account="57606500"),
        SapLine(JAIPUR2, "-300.00", "Consumption", doc_type="SS", document_no="1900000002", account="55106000"),
        SapLine(NAGPUR2, "1000.00", "REVENUE RE_CLASS", doc_type="SS", document_no="1900000007", account="57604500"),
    ]))
    ptoc = _upload(maker, "ptoc", write_ptoc(tmp_path / "PTOC.xlsx", [("8750000001", "8710000001")]))
    stage2 = maker.post("/api/revenue/stage2/runs", json={"stage1_run_id": stage1["id"], "sap_upload_id": sap["id"],
                                                          "ptoc_upload_id": ptoc["id"]})
    assert stage2.status_code == 200, stage2.text
    t1 = _upload(maker, "manual_tracker", write_tracker(tmp_path / "Kunal.xlsx", [
        TrackerLine("1900000001", "P070110600", "57606500", "2000", client="ACME LTD"),
        TrackerLine("1900000001", "P070110600", "24000601", "-2000"),
    ], sheet="Main DATA"))
    assert t1["ok"] and t1["rows"] == 2
    t2 = _upload(maker, "manual_tracker", write_tracker(tmp_path / "Manan.xlsx", [
        TrackerLine("1900000002", "P080110100", "55106000", "-300"),  # wrong PC: Jaipur -1 for -2
    ], sheet="May"))
    r = maker.post("/api/revenue/stage3/runs", json={"stage2_run_id": stage2.json()["id"], "start_serial": 49151,
                                                      "tracker_upload_ids": [t1["id"], t2["id"]]})
    assert r.status_code == 200, r.text
    return maker, r.json(), (t1, t2)


def test_run_figures(stage3):
    maker, run, _ = stage3
    assert run["controls_ok"] and run["start_serial"] == 49151
    assert run["statuses"]["Sign reversed"]["items"] == 1 and run["statuses"]["PC differs"]["items"] == 1
    assert run["statuses"]["Only in SAP"]["items"] == 1  # the reclass
    assert run["blocks"]["Reversal"]["rows"] == 1  # RO 7100 reversed, the agreement deal kept
    assert run["final_total_paise"] == run["sap_total_paise"] and run["residuals"] == 0
    assert run["pending"] == {"items": 2, "items_needed": 2, "proposals": 2, "proposals_total": 2}

    items = maker.get(f"/api/revenue/stage3/runs/{run['id']}/items", params={"needs_decision": True}).json()
    assert {i["status"] for i in items["items"]} == {"PC differs", "Only in SAP"}
    detail = maker.get(f"/api/revenue/stage3/runs/{run['id']}/item",
                       params={"document_no": "1900000002", "profit_center": JAIPUR2}).json()
    assert detail["tracker_pcs"] == ["P080110100"] and detail["sap"][0]["paired_with"] == detail["tracker"][0]["line_id"]
    proposals = maker.get(f"/api/revenue/stage3/runs/{run['id']}/proposals").json()
    assert {p["kind"] for p in proposals} == {"zero_rows", "reverse_rows"}
    assert maker.get("/api/revenue/stage3/next-serial", params={"month": "202608"}).json()["next_serial"] == run["end_serial"] + 1


def test_decide_submit_approve_lock_and_final_file(stage3, login):
    maker, run, _ = stage3
    checker = login("checker1")
    base = f"/api/revenue/stage3/runs/{run['id']}"
    blocked = maker.post(f"{base}/submit", json={})
    assert blocked.status_code == 409 and "need a decision" in blocked.json()["detail"]

    reclass = next(p for p in maker.get(f"{base}/proposals").json() if p["kind"] == "reverse_rows")
    rejected = maker.put(f"{base}/proposals/{reclass['id']}", json={"decision": "Rejected", "comment": "show as one row"})
    assert rejected.status_code == 200, rejected.text
    after = rejected.json()["run"]
    assert "Reversal" not in after["blocks"] and after["final_total_paise"] == after["sap_total_paise"]
    for p in maker.get(f"{base}/proposals").json():
        assert maker.put(f"{base}/proposals/{p['id']}", json={"decision": "Accepted"}).status_code == 200
    assert maker.put(f"{base}/proposals/x", json={"decision": "Maybe"}).status_code == 404
    for item in maker.get(f"{base}/items", params={"needs_decision": True}).json()["items"]:
        r = maker.put(f"{base}/reviews", json={"document_no": item["document_no"], "profit_center": item["profit_center"],
                                               "decision": "Accepted", "comment": "checked with Finance"})
        assert r.status_code == 200, r.text
    assert maker.get(base).json()["pending"]["items"] == 0

    assert maker.post(f"{base}/submit", json={}).json()["state"] == "submitted"
    assert maker.post(f"{base}/approve", json={}).status_code == 403
    assert checker.post(f"{base}/approve", json={"comment": "ok"}).json()["state"] == "approved"
    locked = maker.put(f"{base}/proposals/{reclass['id']}", json={"decision": "Rejected"})
    assert locked.status_code == 409

    final = maker.get(f"{base}/final-file")
    assert final.status_code == 200 and "Final revenue Jul 2026" in final.headers["content-disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(final.content), read_only=True)
    assert wb.sheetnames == ["Final revenue Jul 2026", "Manual entries Jul'26", "Adjustments", "Manual entry reco",
                             "Station tie-out", "Notes"]
    rows = list(wb["Final revenue Jul 2026"].iter_rows(values_only=True))
    assert len(rows[0]) == 80 and rows[0][-1] == "Manual Entry Tracker" and rows[1][0] == 49151

    merged = maker.get(f"{base}/manual-entries")
    assert merged.status_code == 200 and "Manual entries Jul 2026" in merged.headers["content-disposition"]
    sheet = list(openpyxl.load_workbook(io.BytesIO(merged.content), read_only=True)["Manual entries Jul'26"]
                 .iter_rows(values_only=True))
    assert len(sheet[0]) == 34 and sheet[0][0] == "Sr. No." and sheet[0][29] == "Commercial type ID"
    with get_engine().connect() as conn:
        actions = {r[0] for r in conn.execute(text("SELECT action FROM audit_log"))}
    assert {"stage3_run_created", "stage3_adjustment_decided", "stage3_item_reviewed", "stage3_run_submitted",
            "stage3_run_approved", "final_revenue_downloaded", "manual_entries_downloaded"} <= actions


def test_same_tracker_twice_is_refused(stage3):
    maker, run, (t1, _) = stage3
    r = maker.post("/api/revenue/stage3/runs", json={"stage2_run_id": run["stage2_run_id"], "tracker_upload_ids": [t1["id"], t1["id"]]})
    assert r.status_code == 422 and "twice" in r.text


def test_every_upload_source_fits_its_column():
    from app.models import Upload
    from app.services.uploads import HANDLERS

    assert all(len(name) <= Upload.__table__.c.source.type.length for name in HANDLERS)
