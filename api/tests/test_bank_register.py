"""The open items register: each month keeps its own lines, earlier items are brought forward, decided
once, cleared later; deleting and re-running months. Synthetic data only."""

import io

import openpyxl
import pytest
from sqlalchemy import text

from app.db import get_engine
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc

ACCOUNT = "HDFC 9999"


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def month(tmp_path, login):
    maker = login("maker1")

    def _month(name, gl_lines, bank_lines, expect=200):
        gl = _upload(maker, "sap_gl", write_gl(tmp_path / f"gl_{name}.xlsx", gl_lines))
        bank = _upload(maker, "hdfc", write_hdfc(tmp_path / f"bank_{name}.xlsx", bank_lines))
        r = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": bank["id"], "account": ACCOUNT})
        assert r.status_code == expect, r.text
        return r.json()
    return maker, _month


def paid(day, n):  # one matched pair so every month has some activity
    return Gl(f"40699{n:05d}", day, -10, assignment=f"6{n:011d}"), Bank(day, "NEFT", -10, f"6{n:011d}")


APRIL_GL = [Gl("4060000100", "2026-04-10", -2000, check_no="054830"),            # cheque, presented in June
            Gl("4060000101", "2026-04-20", -500), Gl("4060000102", "2026-04-20", -500)]  # two alike: for people
APRIL_BANK = [Bank("2026-04-20", "IMPS A", -500, "R1"), Bank("2026-04-21", "IMPS B", -500, "R2")]


def three_months(month):
    maker, make = month
    g, b = paid("2026-04-02", 1)
    april = make("apr", APRIL_GL + [g], APRIL_BANK + [b])
    g, b = paid("2026-05-04", 2)
    may = make("may", [g], [b])
    g, b = paid("2026-06-03", 3)
    june = make("jun", [g], [b, Bank("2026-06-15", "Chq Paid-CTS S3-VENDOR", -2000, "54830")])
    return maker, april, may, june


def register(maker, **params):
    r = maker.get("/api/bank/register", params={"account": ACCOUNT, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_each_month_keeps_its_own_lines_and_earlier_items_are_brought_forward(month):
    maker, april, may, june = three_months(month)
    assert (april["counts"]["sap_open"], april["counts"]["bank_open"]) == (3, 2)
    assert (may["counts"]["sap_open"], may["counts"]["bank_open"]) == (0, 0)  # May's own lines all matched
    assert (may["counts"]["bf_sap"], may["counts"]["bf_bank"]) == (3, 2)       # April's, brought forward
    assert may["brs"]["brought_forward"]["sap"]["amount"] == -300_000
    assert june["counts"]["prior_items"] == 1 and june["counts"]["bf_sap"] == 2  # the cheque cleared in June
    # May's position at its own month end does not change because June cleared the cheque
    may_now = maker.get(f"/api/bank/runs/{may['id']}").json()
    assert may_now["counts"]["bf_sap"] == 3
    open_now = register(maker)
    assert open_now["totals"]["sap"]["lines"] == 2 and open_now["totals"]["bank"]["lines"] == 2
    cleared = register(maker, status="cleared")["items"]
    assert [(i["origin_month"], i["cleared_month"], i["cleared_run_id"]) for i in cleared] == [("2026-04", "2026-06", june["id"])]
    excel = maker.get("/api/bank/register/excel", params={"account": ACCOUNT})
    assert excel.status_code == 200
    book = openpyxl.load_workbook(io.BytesIO(excel.content), read_only=True)
    assert book.sheetnames == ["Summary", "Open items"] and book["Open items"].max_row == 5  # header + 4 items


def test_a_decision_is_made_once(month):
    maker, april, may, june = three_months(month)
    line = maker.get(f"/api/bank/runs/{april['id']}/lines", params={"side": "bank"}).json()["items"][0]
    r = maker.put(f"/api/bank/runs/{april['id']}/reviews/line:{line['id']}", json={"decision": "Accepted", "comment": "seen"})
    assert r.status_code == 200, r.text
    item = next(i for i in register(maker)["items"] if i["line_id"] == line["id"])
    assert item["decision"] == "Accepted"
    for run in (may, june):  # the later months count it as decided
        progress = maker.get(f"/api/bank/runs/{run['id']}").json()["reviews"]
        assert f"item:{item['id']}" in [f"item:{item['id']}"] and f"item:{item['id']}" not in progress["missing"]
    may_progress = maker.get(f"/api/bank/runs/{may['id']}").json()["reviews"]
    assert may_progress["needed"] - may_progress["done"] == 4  # May's other brought-forward items
    r = maker.put(f"/api/bank/register/items/{item['id']}/decision", json={"decision": "Needs fix", "comment": "ask"})
    assert r.status_code == 200 and register(maker)["items"][0]["id"]


def test_manual_match_in_an_earlier_month_updates_later_months(month):
    maker, april, may, june = three_months(month)
    lines = maker.get(f"/api/bank/runs/{april['id']}/lines").json()["items"]
    sap = [l["id"] for l in lines if l["side"] == "sap" and l["amount"] == -50_000]
    bank = [l["id"] for l in lines if l["side"] == "bank"]
    r = maker.post(f"/api/bank/runs/{april['id']}/matches", json={"gl": sap[:1], "bank": bank[:1], "reason": "IMPS A paid it"})
    assert r.status_code == 200, r.text
    for run in (may, june):
        counts = maker.get(f"/api/bank/runs/{run['id']}").json()["counts"]
        assert counts["bf_bank"] == 1
    cheque = next(l["id"] for l in lines if l["amount"] == -200_000)
    r = maker.post(f"/api/bank/runs/{april['id']}/matches", json={"gl": [cheque], "bank": [bank[1]], "reason": "wrong one"})
    assert r.status_code == 409 and "cleared in 2026-06" in r.json()["detail"]


def test_register_match_clears_in_the_latest_month(month):
    maker, april, may, june = three_months(month)
    items = register(maker)["items"]
    pair = [next(i["id"] for i in items if i["side"] == "sap"), next(i["id"] for i in items if i["side"] == "bank")]
    r = maker.post("/api/bank/register/match", json={"account": ACCOUNT, "items": pair, "reason": "same IMPS payment"})
    assert r.status_code == 200, r.text
    assert r.json()["run"]["id"] == june["id"]
    june_now = maker.get(f"/api/bank/runs/{june['id']}").json()
    counts = june_now["counts"]
    assert (counts["prior_items"], counts["prior_bank_items"], counts["bf_sap"], counts["bf_bank"]) == (2, 1, 1, 1)
    assert june_now["controls_ok"]
    assert maker.get(f"/api/bank/runs/{may['id']}").json()["counts"]["bf_sap"] == 3  # May still saw them open
    with get_engine().begin() as conn:
        conn.execute(text("update bank_runs set state = 'approved' where id = :i"), {"i": june["id"]})
    rest = [i["id"] for i in register(maker)["items"]][:2]
    r = maker.post("/api/bank/register/match", json={"account": ACCOUNT, "items": rest, "reason": "another pair"})
    assert r.status_code == 409 and "start next month" in r.json()["detail"]


def test_months_are_built_in_order_and_only_the_latest_draft_is_deleted(month):
    maker, make = month
    g, b = paid("2026-04-02", 1)
    april = make("apr", APRIL_GL + [g], APRIL_BANK + [b])
    g, b = paid("2026-05-04", 2)
    may = make("may", [g], [b, Bank("2026-05-12", "Chq Paid-CTS S3-VENDOR", -2000, "54830")])
    g, b = paid("2026-03-04", 4)
    assert "built in order" in make("mar", [g], [b], expect=409)["detail"]
    r = maker.post(f"/api/bank/runs/{april['id']}/delete", json={"reason": "wrong files"})
    assert r.status_code == 409
    assert maker.post(f"/api/bank/runs/{may['id']}/delete", json={"reason": "wrong files"}).status_code == 200
    reopened = register(maker)
    assert reopened["totals"]["sap"]["lines"] == 3  # the cheque May had cleared is open again


def test_rerun_keeps_decisions_and_match_reviews(month):
    maker, april, may, june = three_months(month)
    line = maker.get(f"/api/bank/runs/{april['id']}/lines", params={"side": "sap"}).json()["items"][0]
    maker.put(f"/api/bank/runs/{april['id']}/reviews/line:{line['id']}", json={"decision": "Accepted", "comment": "ok"})
    flagged = maker.get(f"/api/bank/runs/{june['id']}/matches", params={"flagged": True}).json()["items"]
    for m in flagged:
        maker.put(f"/api/bank/runs/{june['id']}/reviews/match:{m['match_no']}", json={"decision": "Accepted"})
    r = maker.post(f"/api/bank/runs/{april['id']}/rebuild")
    assert r.status_code == 200, r.text
    new = r.json()["runs"]
    assert [x["month"] for x in new] == ["2026-04", "2026-05", "2026-06"]
    assert {x["id"] for x in new}.isdisjoint({april["id"], may["id"], june["id"]})
    kept = next(i for i in register(maker)["items"] + register(maker, status="cleared")["items"]
                if i["data"].get("doc_no") == line["doc_no"])
    assert kept["decision"] == "Accepted"
    june_new = maker.get(f"/api/bank/runs/{new[2]['id']}").json()
    assert june_new["counts"]["prior_items"] == 1
    flagged_new = maker.get(f"/api/bank/runs/{new[2]['id']}/matches", params={"flagged": True}).json()["items"]
    assert len(flagged_new) == len(flagged) and all(m["review"]["decision"] == "Accepted" for m in flagged_new)


def test_old_run_link_points_to_the_run_that_replaced_it(month):
    maker, april, may, june = three_months(month)
    first = maker.post(f"/api/bank/runs/{april['id']}/rebuild").json()["runs"]
    second = maker.post(f"/api/bank/runs/{first[0]['id']}/rebuild").json()["runs"]  # re-run again: follow the chain
    r = maker.get(f"/api/bank/runs/{may['id']}")
    assert r.status_code == 404
    assert r.json()["detail"]["replaced_by"] == second[1]["id"] and second[1]["month"] == "2026-05"
    assert maker.get(f"/api/bank/runs/{first[2]['id']}").json()["detail"]["replaced_by"] == second[2]["id"]
    assert maker.get("/api/bank/runs/999999").json()["detail"] == "Bank reco run not found"


def test_one_decision_for_many_items_and_cleared_later(month):
    maker, april, may, june = three_months(month)
    lines = maker.get(f"/api/bank/runs/{april['id']}/lines").json()["items"]
    cheque = next(l for l in lines if l["amount"] == -200_000)
    assert cheque["cleared_in"] == {"month": "2026-06", "run_id": june["id"], "level": "L2 Reference"}
    april_view = maker.get(f"/api/bank/runs/{april['id']}").json()
    assert april_view["cleared_later"] == {"lines": 1, "amount": -200_000}
    assert april_view["needs_look"] == 4  # 5 open at April's end, the cheque cleared in June
    targets = [f"line:{l['id']}" for l in lines]
    r = maker.put(f"/api/bank/runs/{april['id']}/reviews", json={"targets": targets, "decision": "Accepted", "comment": "seen"})
    assert r.status_code == 200, r.text
    assert r.json()["progress"]["missing"] == []
    assert maker.get(f"/api/bank/runs/{april['id']}").json()["needs_look"] == 0  # every line has a decision
    with get_engine().connect() as conn:
        actions = [a for (a,) in conn.execute(text("select action from audit_log where action like 'bank_reviewed%'"))]
    assert actions == ["bank_reviewed_bulk"]  # one entry listing every target
    assert maker.put(f"/api/bank/runs/{april['id']}/reviews", json={"targets": ["line:nope"], "decision": "Accepted"}).status_code == 404

    items = [i["id"] for i in register(maker, before="2026-06")["items"]]
    r = maker.put("/api/bank/register/decisions", json={"account": ACCOUNT, "items": items, "decision": "Needs fix", "comment": "ask"})
    assert r.status_code == 200 and r.json()["decided"] == len(items)
    assert {i["decision"] for i in register(maker)["items"]} == {"Needs fix"}


def test_set_aside_by_hand_from_the_register_and_by_rule(month, login):
    maker, april, may, june = three_months(month)
    lines = maker.get(f"/api/bank/runs/{june['id']}/lines").json()["items"]
    assert lines == []  # June's own lines all matched; use the register for April's items
    items = register(maker)["items"]
    one = next(i for i in items if i["side"] == "bank")
    r = maker.post("/api/bank/register/set-aside", json={"account": ACCOUNT, "items": [one["id"]], "reason": "Not ours"})
    assert r.status_code == 200, r.text
    june_now = maker.get(f"/api/bank/runs/{june['id']}").json()
    assert june_now["counts"]["bf_bank"] == 1 and june_now["controls_ok"]
    assert maker.get(f"/api/bank/runs/{may['id']}").json()["counts"]["bf_bank"] == 2  # May still had it
    gone = register(maker, status="cleared")["items"]
    assert any(i["id"] == one["id"] and i["cleared_how"]["level"] == "Set aside" for i in gone)
    r = maker.post("/api/bank/register/bring-back", json={"account": ACCOUNT, "items": [one["id"]], "reason": "Ours after all"})
    assert r.status_code == 200 and maker.get(f"/api/bank/runs/{june['id']}").json()["counts"]["bf_bank"] == 2

    april_lines = maker.get(f"/api/bank/runs/{april['id']}/lines").json()["items"]
    target = next(l for l in april_lines if l["side"] == "bank")
    r = maker.post(f"/api/bank/runs/{april['id']}/set-aside", json={"lines": [target["id"]], "reason": "Duplicate line"})
    assert r.status_code == 200, r.text
    assert len(maker.get(f"/api/bank/runs/{april['id']}/lines", params={"state": "set_aside"}).json()["items"]) == 1
    assert maker.get(f"/api/bank/runs/{may['id']}").json()["counts"]["bf_bank"] == 1  # later months follow
    with get_engine().connect() as conn:
        assert "bank_set_aside" in [a for (a,) in conn.execute(text("select action from audit_log"))]

    admin = login("admin1")
    current = admin.get("/api/bank/settings").json()["active"]["settings"]
    settings = dict(current, set_aside_rules=[{"name": "Small differences", "field": "amount_at_most", "value": "1", "side": "both"}])
    assert admin.put("/api/bank/settings", json={"settings": settings, "note": "test rule"}).status_code == 200
    bad = dict(settings, set_aside_rules=[{"name": "x", "field": "nope", "value": "1"}])
    assert admin.put("/api/bank/settings", json={"settings": bad, "note": "bad"}).status_code == 400
