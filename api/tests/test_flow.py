import io

import openpyxl
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import get_engine
from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, write_report


def _files(tmp_path, obr_rows, emsis_rows):
    return (write_report(tmp_path / "obr.xlsx", OBR, obr_rows),
            write_report(tmp_path / "emsis.xlsx", EMSIS, emsis_rows))


def _upload(client, source, path):
    with open(path, "rb") as handle:
        return client.post("/api/uploads", data={"source": source},
                           files={"file": (path.name, handle, "application/octet-stream")})


@pytest.fixture
def sample(tmp_path):
    obr = [Row(1, 0, "100.00"), Row(2, 0, "1000.00"), Row(3, 0, "5000.00"),
           Row(4, 0, "50", deal_group="Gaana"), Row(5, 0, "10.00")]
    emsis = [Row(1, 0, "100.00"), Row(2, 0, "1000.40"), Row(3, 0, "5250.00"), Row(4, 0, "50", deal_group="Gaana")]
    return _files(tmp_path, obr, emsis)


def _run(maker, sample) -> dict:
    obr = _upload(maker, "obr", sample[0]).json()
    emsis = _upload(maker, "emsis", sample[1]).json()
    r = maker.post("/api/revenue/runs", json={"obr_upload_id": obr["id"], "emsis_upload_id": emsis["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_login_required_and_wrong_password(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"username": "maker1", "password": "nope"}).status_code == 401


def test_full_maker_checker_flow(login, sample):
    maker, checker = login("maker1"), login("checker1")
    run = _run(maker, sample)
    assert run["month"] == "202606" and run["state"] == "draft" and run["controls_ok"]
    assert run["statuses"]["Amount difference"]["keys"] == 1
    assert run["summary"]["sides"]["obr"]["excluded_by_rule"]["Gaana"]["rows"] == 1

    keys = maker.get(f"/api/revenue/runs/{run['id']}/keys", params={"status": ["Amount difference"]}).json()
    assert [k["key"] for k in keys["items"]] == ["3&0"]
    detail = maker.get(f"/api/revenue/runs/{run['id']}/keys/3%260").json()
    assert detail["rows"]["obr"][0]["net_paise"] == 500000 and detail["rows"]["emsis"][0]["net_paise"] == 525000

    # Submit is blocked until every amount/duration difference has a decision.
    assert maker.get(f"/api/revenue/runs/{run['id']}").json()["pending_decisions"] == 1
    blocked = maker.post(f"/api/revenue/runs/{run['id']}/submit", json={})
    assert blocked.status_code == 409 and "need a review decision" in blocked.json()["detail"]
    review = maker.put(f"/api/revenue/runs/{run['id']}/keys/3%260/review",
                       json={"decision": "Needs fix", "comment": "EMSIS billed 250 extra"})
    assert review.json()["review"]["decision"] == "Needs fix"
    assert maker.get(f"/api/revenue/runs/{run['id']}").json()["pending_decisions"] == 0

    assert maker.post(f"/api/revenue/runs/{run['id']}/approve", json={}).status_code == 403  # maker cannot approve
    assert maker.post(f"/api/revenue/runs/{run['id']}/submit", json={}).json()["state"] == "submitted"
    approved = checker.post(f"/api/revenue/runs/{run['id']}/approve", json={"comment": "ok"})
    assert approved.json()["state"] == "approved" and approved.json()["approved_by"] == "Checker1"

    locked = checker.put(f"/api/revenue/runs/{run['id']}/keys/1%260/review", json={"comment": "late"})
    assert locked.status_code == 409

    excel = checker.get(f"/api/revenue/runs/{run['id']}/excel")
    assert excel.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(excel.content), read_only=True)
    reco = list(wb["Reco"].iter_rows(values_only=True))
    assert reco[1][0] == "3&0" and reco[1][9] == "Needs fix"

    with get_engine().connect() as conn:
        actions = [r[0] for r in conn.execute(text("select action from audit_log order by id"))]
    assert {"upload", "run_created", "key_reviewed", "run_submitted", "run_approved", "excel_downloaded"} <= set(actions)


def test_same_person_cannot_make_and_check(login, sample):
    admin = login("admin1")  # admins hold every role, but still not both on one run
    run = _run(admin, sample)
    admin.put(f"/api/revenue/runs/{run['id']}/keys/3%260/review", json={"decision": "Accepted"})
    admin.post(f"/api/revenue/runs/{run['id']}/submit", json={})
    r = admin.post(f"/api/revenue/runs/{run['id']}/approve", json={})
    assert r.status_code == 403 and "different person" in r.json()["detail"]


def test_checker_can_send_back_with_reason(login, sample):
    maker, checker = login("maker1"), login("checker1")
    run = _run(maker, sample)
    maker.put(f"/api/revenue/runs/{run['id']}/keys/3%260/review", json={"decision": "Accepted"})
    maker.post(f"/api/revenue/runs/{run['id']}/submit", json={})
    assert checker.post(f"/api/revenue/runs/{run['id']}/send-back", json={}).status_code == 400
    back = checker.post(f"/api/revenue/runs/{run['id']}/send-back", json={"comment": "recheck 3&0"})
    assert back.json()["state"] == "draft"


def test_checker_cannot_upload(login, sample):
    assert _upload(login("checker1"), "obr", sample[0]).status_code == 403


def test_unreadable_file_is_rejected_with_reason(login, tmp_path):
    bad = tmp_path / "bad.xlsx"
    import xlsxwriter
    wb = xlsxwriter.Workbook(str(bad))
    wb.add_worksheet().write_row(0, 0, ["Release Order", "Something"])
    wb.close()
    r = _upload(login("maker1"), "obr", bad)
    assert r.status_code == 422 and "Net Amount" in r.json()["detail"]


def test_month_mismatch_blocks_run(login, tmp_path):
    maker = login("maker1")
    obr, emsis = _files(tmp_path, [Row(1, 0, "1")], [Row(1, 0, "1", year_month="202605")])
    o, e = _upload(maker, "obr", obr).json(), _upload(maker, "emsis", emsis).json()
    r = maker.post("/api/revenue/runs", json={"obr_upload_id": o["id"], "emsis_upload_id": e["id"]})
    assert r.status_code == 422
    assert any("Month mismatch" in p["message"] for p in r.json()["detail"]["problems"])


def test_rules_are_versioned_and_admin_only(login, sample):
    maker, admin = login("maker1"), login("admin1")
    rules = maker.get("/api/revenue/rules").json()
    assert rules["active"]["version"] == 1 and len(rules["active"]["rules"]) == 6
    new = [*rules["active"]["rules"], {"name": "Marketing", "field": "deal_group", "operator": "equals",
                                       "values": ["Marketing"]}]
    assert maker.put("/api/revenue/rules", json={"rules": new}).status_code == 403
    saved = admin.put("/api/revenue/rules", json={"rules": new, "note": "test"})
    assert saved.json()["version"] == 2
    bad = admin.put("/api/revenue/rules", json={"rules": [{"name": "x", "field": "nope", "operator": "equals", "values": ["a"]}]})
    assert bad.status_code == 400


def test_excluded_rows_listing(login, sample):
    maker = login("maker1")
    run = _run(maker, sample)
    rows = maker.get(f"/api/revenue/runs/{run['id']}/rows", params={"kind": "excluded"}).json()
    assert rows["total"] == 2 and {r["excluded_rule"] for r in rows["items"]} == {"Gaana"}


def test_audit_log_is_append_only(login, sample):
    _run(login("maker1"), sample)
    with pytest.raises(DBAPIError, match="append-only"):
        with get_engine().begin() as conn:
            conn.execute(text("delete from audit_log"))
