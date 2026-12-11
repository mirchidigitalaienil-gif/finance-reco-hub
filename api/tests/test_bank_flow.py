import io

import openpyxl
import pytest
from sqlalchemy import text

from app.db import get_engine
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


AUG_GL = [
    Gl("4060005231", "2026-08-04", -15000, assignment="608049988468"),
    Gl("4060005300", "2026-08-05", -2500, assignment="608050000001"),
    Gl("4060005302", "2026-08-28", -1800, assignment="608280000009"),          # not presented yet
    Gl("2550007662", "2026-08-24", 15679, assignment="IN22624100564333", doc_type="CR"),  # rounding, late
]
AUG_BANK = [
    Bank("2026-08-04", "4060005231-04 08 2026-HDFCECUR6", -15000, "608049988468"),
    Bank("2026-08-05", "NEFT DR-VENDOR", -2500, "608050000001"),
    Bank("2026-08-29", "NEFT Cr-ICIC0099999-ICICI LOMBARD-IN22624100564333", 15678.61, "IN22624100564333"),
    Bank("2026-08-24", "24082026 CSD SIGN VERF CHGS", -100, ""),                # charge not booked
]


@pytest.fixture
def august(tmp_path, login):
    maker = login("maker1")
    gl = _upload(maker, "sap_gl", write_gl(tmp_path / "gl.xlsx", AUG_GL))
    bank = _upload(maker, "hdfc", write_hdfc(tmp_path / "bank.xlsx", AUG_BANK))
    r = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": bank["id"], "account": "HDFC 2330"})
    assert r.status_code == 200, r.text
    return maker, r.json()


def test_run_summary_and_lists(august):
    maker, run = august
    assert run["month"] == "2026-08" and run["controls_ok"]
    assert run["counts"]["sap_open"] == 1 and run["counts"]["bank_open"] == 1 and run["counts"]["flagged"] == 1
    assert run["brs"]["implied_sap_opening"] == 0
    open_lines = maker.get(f"/api/bank/runs/{run['id']}/lines", params={"state": "open"}).json()
    cats = {l["side"]: l["category"] for l in open_lines["items"]}
    assert cats == {"sap": "Payment in SAP, not yet debited by the bank", "bank": "Bank charge not booked in SAP"}
    flagged = maker.get(f"/api/bank/runs/{run['id']}/matches", params={"flagged": True}).json()
    assert flagged["total"] == 1 and len(flagged["items"][0]["lines"]) == 2
    found = maker.get(f"/api/bank/runs/{run['id']}/matches", params={"q": "608049988468"}).json()
    assert found["items"][0]["level"] == "L1 Document number"


def test_manual_match_and_unmatch_are_checked_and_audited(august):
    maker, run = august
    lines = maker.get(f"/api/bank/runs/{run['id']}/lines").json()["items"]
    sap = next(l for l in lines if l["side"] == "sap")
    bank = next(l for l in lines if l["side"] == "bank")
    bad = maker.post(f"/api/bank/runs/{run['id']}/matches", json={"gl": [sap["id"]], "bank": [bank["id"]], "reason": "try it"})
    assert bad.status_code == 400 and "differ by" in bad.json()["detail"]

    match = maker.get(f"/api/bank/runs/{run['id']}/matches", params={"level": "L1 Document number"}).json()["items"][0]
    broken = maker.post(f"/api/bank/runs/{run['id']}/matches/{match['match_no']}/unmatch", json={"reason": "check this"})
    assert broken.json()["counts"]["sap_open"] == 2
    ids = [l["id"] for l in match["lines"]]
    again = maker.post(f"/api/bank/runs/{run['id']}/matches",
                       json={"gl": [i for i in ids if i.startswith("G")], "bank": [i for i in ids if i.startswith("B")],
                             "reason": "same payment, confirmed with HDFC"})
    assert again.status_code == 200 and again.json()["run"]["counts"]["sap_open"] == 1
    with get_engine().connect() as conn:
        actions = [r[0] for r in conn.execute(text("select action from audit_log order by id"))]
    assert "bank_unmatch" in actions and "bank_manual_match" in actions


def test_submit_needs_opening_and_reviews_then_checker_approves(august, login):
    maker, run = august
    rid = run["id"]
    assert "opening balance" in maker.post(f"/api/bank/runs/{rid}/submit", json={}).json()["detail"]
    opened = maker.put(f"/api/bank/runs/{rid}/opening", json={"sap_opening_rupees": 0}).json()
    assert opened["brs"]["difference"] == 0 and opened["controls_ok"]
    assert "need a review" in maker.post(f"/api/bank/runs/{rid}/submit", json={}).json()["detail"]
    for target in opened["reviews"]["missing"]:
        r = maker.put(f"/api/bank/runs/{rid}/reviews/{target}", json={"decision": "Accepted", "comment": "ok"})
        assert r.status_code == 200
    assert maker.post(f"/api/bank/runs/{rid}/submit", json={}).json()["state"] == "submitted"
    checker = login("checker1")
    assert checker.post(f"/api/bank/runs/{rid}/approve", json={}).json()["state"] == "approved"
    assert maker.post(f"/api/bank/runs/{rid}/matches/1/unmatch", json={"reason": "too late"}).status_code == 409

    wb = openpyxl.load_workbook(io.BytesIO(checker.get(f"/api/bank/runs/{rid}/excel").content), read_only=True)
    assert wb.sheetnames == ["BRS", "Open items", "Brought forward", "Proposed entries", "Flagged matches", "All matches"]
    brs = [r for r in wb["BRS"].iter_rows(values_only=True) if r and r[0]]
    assert any(r[0] == "Difference" and r[1] == 0 for r in brs)


def test_next_month_carries_open_items(august, tmp_path, login):
    maker, run = august
    rid = run["id"]
    maker.put(f"/api/bank/runs/{rid}/opening", json={"sap_opening_rupees": 0})
    for target in maker.get(f"/api/bank/runs/{rid}").json()["reviews"]["missing"]:
        maker.put(f"/api/bank/runs/{rid}/reviews/{target}", json={"decision": "Accepted"})
    maker.post(f"/api/bank/runs/{rid}/submit", json={})
    login("checker1").post(f"/api/bank/runs/{rid}/approve", json={})

    sep_gl = [Gl("4060007000", "2026-09-03", -500, assignment="609030000001"),
              Gl("4060007001", "2026-08-31", -100, assignment="CHG0824", doc_type="SA")]  # August's charge, booked late
    sep_bank = [Bank("2026-09-03", "NEFT", -500, "609030000001"),
                Bank("2026-09-02", "4060005302-28 08 2026-HDFCECUR6", -1800, "608280000009")]  # August payment clears
    gl = _upload(maker, "sap_gl", write_gl(tmp_path / "gl9.xlsx", sep_gl))
    bank = _upload(maker, "hdfc", write_hdfc(tmp_path / "bank9.xlsx", sep_bank))
    sep = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": bank["id"],
                                             "account": "HDFC 2330"}).json()
    assert sep["prior_run_id"] == rid
    assert sep["counts"]["prior_items"] == 1 and sep["counts"]["prior_bank_items"] == 1
    assert sep["counts"]["sap_open"] == 0 and sep["counts"]["bank_open"] == 0


def test_checker_cannot_create_runs_or_match(august, login):
    _, run = august
    checker = login("checker1")
    assert checker.post(f"/api/bank/runs/{run['id']}/matches", json={"gl": ["G1"], "reason": "nope!"}).status_code == 403


def test_open_items_are_brought_forward_from_a_draft_month(august, tmp_path, login):
    maker, run = august  # August stays a draft
    sep_gl = [Gl("4060007000", "2026-09-03", -500, assignment="609030000001")]
    sep_bank = [Bank("2026-09-03", "NEFT", -500, "609030000001"),
                Bank("2026-09-02", "4060005302-28 08 2026-HDFCECUR6", -1800, "608280000009")]
    gl = _upload(maker, "sap_gl", write_gl(tmp_path / "gl9.xlsx", sep_gl))
    bank = _upload(maker, "hdfc", write_hdfc(tmp_path / "bank9.xlsx", sep_bank))
    sep = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": bank["id"],
                                             "account": "HDFC 2330"}).json()
    assert sep["prior_run_id"] == run["id"] and sep["counts"]["sap_open"] == 0
    assert sep["counts"]["prior_items"] == 1  # August's payment cleared in September
    assert sep["counts"]["bf_bank"] == 1 and sep["brs"]["brought_forward"]["bank"]["amount"] == -10_000  # the charge

    nov_gl = [Gl("4060008000", "2026-11-03", -700, assignment="611030000001")]
    nov_bank = [Bank("2026-11-03", "NEFT", -700, "611030000001")]
    gl = _upload(maker, "sap_gl", write_gl(tmp_path / "gl11.xlsx", nov_gl))
    bank = _upload(maker, "hdfc", write_hdfc(tmp_path / "bank11.xlsx", nov_bank))
    nov = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": bank["id"],
                                             "account": "HDFC 2330"}).json()
    messages = [p["message"] for p in maker.get(f"/api/bank/runs/{nov['id']}").json()["problems"]]
    assert nov["prior_run_id"] == sep["id"] and any("No run for 2026-10" in m for m in messages)
