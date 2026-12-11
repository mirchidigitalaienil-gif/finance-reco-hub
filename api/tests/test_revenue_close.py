"""Revenue close through the API: files dropped as they arrive -> each stage runs -> a replaced file re-runs what it
feeds and the decisions carry over -> one sign-off for the month -> the month pack."""

import io
import zipfile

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
BASE = f"/api/revenue/close/{JUL}"
DELHI, JAIPUR2, NAGPUR2 = "P070110100", "P080120100", "P270620100"
ROWS = [Row(6801, 0, "10000.00", year_month=JUL, profit_center=DELHI),
        Row(7002, 0, "0", year_month=JUL, profit_center=JAIPUR2, comm_type="Brand Placement on Radio", er_net="300.00"),
        Row(7100, 0, "1000.00", year_month=JUL, profit_center=NAGPUR2),
        Row(7102, 42343, "3000.00", year_month=JUL, profit_center=NAGPUR2)]
SAP = [SapLine(DELHI, "-10000.00", emsis_header(6801)),
       SapLine(NAGPUR2, "-1000.00", emsis_header(7100)), SapLine(NAGPUR2, "-3000.00", emsis_header(7102)),
       SapLine("P070110600", "-2000.00", "Prebill", doc_type="SS", document_no="1900000001", account="57606500"),
       SapLine(JAIPUR2, "-300.00", "Consumption", doc_type="SS", document_no="1900000002", account="55106000"),
       SapLine(NAGPUR2, "1000.00", "REVENUE RE_CLASS", doc_type="SS", document_no="1900000007", account="57604500")]


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def _attach(client, slot, upload):
    r = client.put(f"{BASE}/files", json={"slot": slot, "upload_id": upload["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def _stage(view, n):
    return view["stages"][n - 1]


def _files(maker, tmp_path):
    obr = [Row(r.ro, r.agr, r.net, year_month=JUL, comm_type=r.comm_type, er_net=r.er_net) for r in ROWS]
    return {
        "obr": _upload(maker, "obr", write_report(tmp_path / "obr.xlsx", OBR, obr)),
        "emsis": _upload(maker, "emsis", write_report(tmp_path / "emsis.xlsx", EMSIS, ROWS)),
        "sap": _upload(maker, "sap_revenue", write_sap_dump(tmp_path / "Rev Dump.xlsx", SAP)),
        "ptoc": _upload(maker, "ptoc", write_ptoc(tmp_path / "PTOC.xlsx", [("8750000001", "8710000001")])),
        "t1": _upload(maker, "manual_tracker", write_tracker(tmp_path / "Kunal.xlsx", [
            TrackerLine("1900000001", "P070110600", "57606500", "2000", client="ACME LTD"),
            TrackerLine("1900000001", "P070110600", "24000601", "-2000"),
        ], sheet="Main DATA")),
        "t2": _upload(maker, "manual_tracker", write_tracker(tmp_path / "Manan.xlsx", [
            TrackerLine("1900000002", "P080110100", "55106000", "-300"),
        ], sheet="May")),
    }


@pytest.fixture
def month(login, tmp_path):
    """July started and every file in: all three stages built."""
    maker = login("maker1")
    files = _files(maker, tmp_path)
    assert maker.post("/api/revenue/close", json={"month": JUL}).status_code == 200
    for slot in ("obr", "emsis", "sap", "ptoc"):
        _attach(maker, slot, files[slot])
    r = maker.put(f"{BASE}/files", json={"slot": "trackers", "upload_ids": [files["t1"]["id"], files["t2"]["id"]]})
    assert r.status_code == 200 and len(r.json()["history"]) == 2  # both trackers, stage 3 waits for the Sl.No.
    view = maker.put(f"{BASE}/settings", json={"tolerance_rupees": 10, "start_serial": 49151}).json()
    assert [s["status"] for s in view["stages"]] == ["built", "built", "built"], view["stages"]
    return maker, view, files


def _decide_all(maker, view):
    """Decide every open item of the three stages from their own pages."""
    s1, s2, s3 = (_stage(view, n)["run"]["id"] for n in (1, 2, 3))
    keys = maker.get(f"/api/revenue/runs/{s1}/keys",
                     params={"status": ["Amount difference", "Duration difference"], "unreviewed": True}).json()
    for k in keys["items"]:
        assert maker.put(f"/api/revenue/runs/{s1}/keys/{k['key']}/review", json={"decision": "Accepted"}).status_code == 200
    for param in maker.get(f"/api/revenue/stage2/runs/{s2}").json()["params"]:
        items = maker.get(f"/api/revenue/stage2/runs/{s2}/items", params={"param": param, "needs_decision": True}).json()
        for i in items["items"]:
            r = maker.put(f"/api/revenue/stage2/runs/{s2}/reviews",
                          json={"param": param, "code": i["code"], "decision": "Accepted", "comment": "seen"})
            assert r.status_code == 200, r.text
    for p in maker.get(f"/api/revenue/stage3/runs/{s3}/proposals").json():
        assert maker.put(f"/api/revenue/stage3/runs/{s3}/proposals/{p['id']}", json={"decision": "Accepted"}).status_code == 200
    for i in maker.get(f"/api/revenue/stage3/runs/{s3}/items", params={"needs_decision": True}).json()["items"]:
        r = maker.put(f"/api/revenue/stage3/runs/{s3}/reviews", json={
            "document_no": i["document_no"], "profit_center": i["profit_center"], "decision": "Accepted", "comment": "ok"})
        assert r.status_code == 200, r.text
    return maker.get(BASE).json()


def test_each_stage_runs_when_its_files_are_in(login, tmp_path):
    maker = login("maker1")
    files = _files(maker, tmp_path)
    view = maker.post("/api/revenue/close", json={"month": JUL}).json()
    assert [s["status"] for s in view["stages"]] == ["waiting", "waiting", "waiting"]
    assert maker.post("/api/revenue/close", json={"month": JUL}).status_code == 409

    view = _attach(maker, "obr", files["obr"])
    assert _stage(view, 1)["status"] == "waiting" and _stage(view, 1)["waiting_for"] == ["EMSIS"]
    view = _attach(maker, "emsis", files["emsis"])
    assert _stage(view, 1)["status"] == "built" and _stage(view, 1)["run"]["facts"][0]["label"] == "Final EMSIS"
    assert _stage(view, 2)["waiting_for"] == ["SAP revenue dump", "PTOC report"]
    _attach(maker, "sap", files["sap"])
    view = _attach(maker, "ptoc", files["ptoc"])
    assert _stage(view, 2)["status"] == "built"
    s2 = maker.get(f"/api/revenue/stage2/runs/{_stage(view, 2)['run']['id']}").json()
    assert s2["stage1_run_id"] == _stage(view, 1)["run"]["id"] and s2["close"]["current"]

    view = _attach(maker, "trackers", files["t1"])
    view = _attach(maker, "trackers", files["t2"])
    # no earlier month in the Hub: stage 3 waits for the first Sl.No.
    assert _stage(view, 3)["status"] == "waiting" and _stage(view, 3)["waiting_for"] == ["the first Sl.No."]
    assert view["settings"]["effective_start_serial"] is None
    view = maker.put(f"{BASE}/settings", json={"tolerance_rupees": 10, "start_serial": 49151}).json()
    s3 = _stage(view, 3)["run"]
    assert _stage(view, 3)["status"] == "built" and s3["facts"][0]["value"] == s3["facts"][1]["value"]
    assert [f["file_name"] for f in view["files"]["trackers"]] == ["Kunal.xlsx", "Manan.xlsx"]
    assert len(view["history"]) == 3

    assert maker.put(f"{BASE}/files", json={"slot": "trackers", "upload_id": files["t1"]["id"]}).status_code == 409


def test_files_that_do_not_fit_are_refused(login, tmp_path):
    maker = login("maker1")
    maker.post("/api/revenue/close", json={"month": JUL})
    june = _upload(maker, "emsis", write_report(tmp_path / "emsis-jun.xlsx", EMSIS, [Row(6801, 0, "100.00")]))
    r = maker.put(f"{BASE}/files", json={"slot": "emsis", "upload_id": june["id"]})
    assert r.status_code == 422 and "Jun 2026" in r.text
    other = _upload(maker, "sap_revenue", write_sap_dump(tmp_path / "Rev Dump May.xlsx",
                                                          [SapLine(DELHI, "-10.00", period="2026/02")]))
    r = maker.put(f"{BASE}/files", json={"slot": "sap", "upload_id": other["id"]})
    assert r.status_code == 422 and "2026/04" in r.text
    ptoc = _upload(maker, "ptoc", write_ptoc(tmp_path / "PTOC.xlsx", [("8750000001", "8710000001")]))
    r = maker.put(f"{BASE}/files", json={"slot": "sap", "upload_id": ptoc["id"]})
    assert r.status_code == 422 and "not the SAP revenue dump" in r.text
    assert maker.put(f"{BASE}/files", json={"slot": "other", "upload_id": ptoc["id"]}).status_code == 422
    assert login("checker1").put(f"{BASE}/files", json={"slot": "ptoc", "upload_id": ptoc["id"]}).status_code == 403


def test_replaced_file_reruns_what_it_feeds_and_decisions_carry_over(month, tmp_path):
    maker, view, files = month
    view = _decide_all(maker, view)
    assert view["pending"] == 0
    s1, s2, s3 = (_stage(view, n)["run"]["id"] for n in (1, 2, 3))

    # a late tracker: only stage 3 runs again, and every decision made on it carries over
    late = _upload(maker, "manual_tracker", write_tracker(tmp_path / "Sudip.xlsx", [
        TrackerLine("1900000009", "P070110600", "57606500", "500")], sheet="Format"))
    view = _attach(maker, "trackers", late)
    assert [_stage(view, n)["run"]["id"] for n in (1, 2)] == [s1, s2] and _stage(view, 3)["run"]["id"] != s3
    new3 = _stage(view, 3)["run"]["id"]
    proposals = maker.get(f"/api/revenue/stage3/runs/{new3}/proposals").json()
    assert proposals and all(p["decision"] == "Accepted" and p["comment"].endswith(f"carried from run #{s3}")
                             for p in proposals)
    items = maker.get(f"/api/revenue/stage3/runs/{new3}/items", params={"needs_decision": True}).json()["items"]
    assert {i["status"] for i in items} >= {"PC differs", "Only in SAP", "Only in trackers"}
    assert all(i["review"]["decision"] == "Accepted" for i in items if i["document_no"] != "1900000009")
    assert _stage(view, 3)["run"]["pending"] == 1  # only the new tracker's line
    old = maker.get(f"/api/revenue/stage3/runs/{s3}").json()["close"]
    assert old == {"month": JUL, "state": "draft", "current": False, "current_run_id": new3}

    # the tracker taken out again: back to two trackers, nothing left to decide
    view = maker.delete(f"{BASE}/trackers/{late['id']}").json()
    assert _stage(view, 3)["run"]["pending"] == 0
    before = [_stage(view, n)["run"]["id"] for n in (1, 2, 3)]

    # EMSIS uploaded again: all three stages run again, the decisions follow
    again = _upload(maker, "emsis", write_report(tmp_path / "emsis-again.xlsx", EMSIS, ROWS))
    view = _attach(maker, "emsis", again)
    assert view["stages"][0]["error"] is None and all(_stage(view, n)["run"]["id"] != before[n - 1] for n in (1, 2, 3))
    assert view["pending"] == 0 and all(s["status"] == "built" for s in view["stages"])
    s2_new = _stage(view, 2)["run"]["id"]
    assert maker.get(f"/api/revenue/stage2/runs/{s2_new}").json()["stage1_run_id"] == _stage(view, 1)["run"]["id"]
    with get_engine().connect() as conn:
        reasons = [r[0] for r in conn.execute(text(
            "SELECT details->>'reason' FROM audit_log WHERE action = 'revenue_close_stage_run' ORDER BY id"))]
    assert reasons[-3:] == ["EMSIS replaced: emsis-again.xlsx"] * 3


def test_one_sign_off_for_the_month(month, login):
    maker, view, _ = month
    checker = login("checker1")
    blocked = maker.post(f"{BASE}/submit", json={})
    assert blocked.status_code == 409 and "every difference decided" in blocked.json()["detail"]
    view = _decide_all(maker, view)
    runs = [(_stage(view, 1)["run"]["id"], "/api/revenue/runs"), (_stage(view, 2)["run"]["id"], "/api/revenue/stage2/runs"),
            (_stage(view, 3)["run"]["id"], "/api/revenue/stage3/runs")]
    for run_id, base in runs:  # the stage pages no longer sign off on their own
        r = maker.post(f"{base}/{run_id}/submit", json={})
        assert r.status_code == 409 and "signed off with the month" in r.text

    assert maker.post(f"{BASE}/submit", json={"comment": "July"}).json()["state"] == "submitted"
    assert all(maker.get(f"{base}/{run_id}").json()["state"] == "submitted" for run_id, base in runs)
    assert maker.put(f"{BASE}/settings", json={"tolerance_rupees": 5}).status_code == 409
    assert checker.post(f"{BASE}/send-back", json={}).status_code == 400
    assert checker.post(f"{BASE}/send-back", json={"comment": "check RO 7100"}).json()["state"] == "draft"
    assert all(maker.get(f"{base}/{run_id}").json()["state"] == "draft" for run_id, base in runs)

    maker.post(f"{BASE}/submit", json={})
    assert maker.post(f"{BASE}/approve", json={}).status_code == 403
    assert login("maker2").post(f"{BASE}/approve", json={}).status_code == 403  # not a checker
    approved = checker.post(f"{BASE}/approve", json={"comment": "ok"}).json()
    assert approved["state"] == "approved" and approved["approved_by"] == "Checker1"
    assert all(maker.get(f"{base}/{run_id}").json()["state"] == "approved" for run_id, base in runs)
    assert maker.post(f"{BASE}/stages/3/run").status_code == 409
    assert [c["month"] for c in maker.get("/api/revenue/close").json()] == [JUL]

    pack = maker.get(f"{BASE}/pack")
    assert pack.status_code == 200 and "Revenue close Jul 2026 (approved).zip" in pack.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(pack.content))
    names = archive.namelist()
    assert len(names) == 6 and any(n.startswith("Final revenue Jul 2026") for n in names)
    for name in names:
        openpyxl.load_workbook(io.BytesIO(archive.read(name)), read_only=True)
    with get_engine().connect() as conn:
        actions = {r[0] for r in conn.execute(text("SELECT action FROM audit_log"))}
    assert {"revenue_close_started", "revenue_close_file", "revenue_close_stage_run", "revenue_close_submitted",
            "revenue_close_sent_back", "revenue_close_approved", "revenue_close_pack_downloaded"} <= actions


def test_run_a_stage_again(month):
    maker, view, _ = month
    s3 = _stage(view, 3)["run"]["id"]
    view = maker.post(f"{BASE}/stages/3/run").json()
    assert _stage(view, 3)["run"]["id"] != s3 and _stage(view, 3)["status"] == "built"
    assert maker.post(f"{BASE}/stages/4/run").status_code == 422
