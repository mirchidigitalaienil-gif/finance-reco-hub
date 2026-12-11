"""Weekly bank reco: each upload is one week's run; repeated days are checked against earlier weeks."""

from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc

ACCOUNT = "HDFC 2340"

WEEK1_GL = [
    Gl("4060001001", "2026-08-03", -1000, assignment="REF1001"),
    Gl("4060001002", "2026-08-07", -2000, assignment="REF1002"),  # paid by the bank in week 2
]
WEEK1_BANK = [Bank("2026-08-03", "NEFT DR-VENDOR A", -1000, "REF1001")]

WEEK2_GL = [
    # posted on 5 Aug but keyed in on 12 Aug: matched on the entry date, so it belongs to week 2
    Gl("4060001003", "2026-08-05", -3000, assignment="", entry_date="2026-08-12", text="CHARGES"),
]
WEEK2_BANK = [
    Bank("2026-08-10", "NEFT DR-VENDOR B", -2000, "REF1002"),
    Bank("2026-08-12", "MISC DEBIT", -3000, ""),
]


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source},
                        files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def _week(maker, tmp_path, name, gl, bank, opening=0.0, **extra):
    g = _upload(maker, "sap_gl", write_gl(tmp_path / f"{name}_gl.xlsx", gl))
    b = _upload(maker, "hdfc", write_hdfc(tmp_path / f"{name}_bank.xlsx", bank, opening=opening))
    return maker.post("/api/bank/runs", json={"sap_upload_id": g["id"], "bank_upload_id": b["id"],
                                              "account": ACCOUNT, **extra})


def test_weeks_follow_on_and_carry_open_items(tmp_path, login):
    maker = login("maker1")
    w1 = _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK)
    assert w1.status_code == 200, w1.text
    w1 = w1.json()
    assert w1["weekly"] and (w1["period_start"], w1["period_end"]) == ("2026-08-03", "2026-08-07")
    assert w1["counts"]["sap_matched"] == 1  # REF1002 is still open at the week's end

    w2 = _week(maker, tmp_path, "w2", WEEK2_GL, WEEK2_BANK, opening=-1000)
    assert w2.status_code == 200, w2.text
    w2 = w2.json()
    assert (w2["period_start"], w2["period_end"]) == ("2026-08-08", "2026-08-12")
    assert w2["cleared_later"] is not None
    matches = maker.get(f"/api/bank/runs/{w2['id']}/matches").json()
    rows = matches["items"] if isinstance(matches, dict) else matches
    # week 1's open payment cleared in week 2, and the entry-dated SAP line matched the same day's debit
    assert len(rows) == 2, rows
    register = maker.get("/api/bank/register", params={"account": ACCOUNT, "status": "all"}).json()
    item = next(i for i in register["items"] if i["data"].get("doc_no") == "4060001002")
    assert item["origin_month"] == "2026-08-07" and item["cleared_month"] == "2026-08-12"


def test_entry_date_is_the_matching_date(tmp_path, login):
    maker = login("maker1")
    r = _week(maker, tmp_path, "w", WEEK2_GL, [Bank("2026-08-12", "MISC DEBIT", -3000, "")])
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["counts"]["sap_matched"] == 1  # 7 days from the posting date, the same day as the entry date
    lines = maker.get(f"/api/bank/runs/{run['id']}/lines", params={"side": "sap", "state": "all"}).json()
    line = (lines["items"] if isinstance(lines, dict) else lines)[0]
    assert (line["date"], line["posting_date"], line["entry_date"]) == ("2026-08-12", "2026-08-05", "2026-08-12")


def test_repeated_days_are_skipped(tmp_path, login):
    maker = login("maker1")
    assert _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).status_code == 200
    # the week 2 statement starts on 3 Aug again: that day's line is already reconciled
    r = _week(maker, tmp_path, "w2", WEEK2_GL, WEEK1_BANK + WEEK2_BANK)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["counts"]["bank_lines"] == 2
    assert any("already in earlier weeks were left out" in p["message"] for p in
               maker.get(f"/api/bank/runs/{run['id']}").json()["problems"])


def test_mismatch_asks_for_a_reset_and_the_reset_reruns_the_weeks(tmp_path, login):
    maker = login("maker1")
    w1 = _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).json()
    late = WEEK2_GL + [Gl("4060001099", "2026-08-06", -500, assignment="REF1099")]  # keyed in for week 1, never seen
    r = _week(maker, tmp_path, "w2", late, WEEK2_BANK, opening=-1000)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["reset_from"] == "2026-08-06" and detail["count"] == 1
    assert detail["mismatches"][0]["kind"] == "new"
    assert [x["id"] for x in detail["runs"]] == [w1["id"]]

    r = _week(maker, tmp_path, "w2b", late, WEEK2_BANK, opening=-1000, reset_from=detail["reset_from"])
    assert r.status_code == 200, r.text
    run = r.json()
    assert (run["period_start"], run["period_end"], run["files"]) == ("2026-08-03", "2026-08-12", 2)
    assert maker.get(f"/api/bank/runs/{w1['id']}").status_code == 404
    assert run["counts"]["sap_lines"] == 4 and run["counts"]["bank_lines"] == 3


def test_balance_that_does_not_follow_on_is_a_mismatch(tmp_path, login):
    maker = login("maker1")
    assert _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).status_code == 200
    r = _week(maker, tmp_path, "w2", WEEK2_GL, WEEK2_BANK, opening=5000)  # week 1 closed at -1,000
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["mismatches"][0]["kind"] == "balance" and detail["reset_from"] == "2026-08-07"


def test_reset_refuses_approved_weeks(tmp_path, login):
    maker = login("maker1")
    w1 = _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).json()
    late = WEEK2_GL + [Gl("4060001099", "2026-08-06", -500, assignment="REF1099")]
    with_db_state = maker.post(f"/api/bank/runs/{w1['id']}/submit", json={})
    if with_db_state.status_code != 200:  # submit needs every decision; mark the run submitted directly
        from app.db import _session_factory
        from app.models import BankRun
        db = _session_factory()()
        db.get(BankRun, w1["id"]).state = "approved"
        db.commit()
        db.close()
    r = _week(maker, tmp_path, "w2", late, WEEK2_BANK, opening=-1000, reset_from="2026-08-06")
    assert r.status_code == 409 and "only draft weeks can be reset" in r.text


# ---------- replacing one side's file, carrying forward, search ----------

def _manual(maker, run_id, gl, bank, reason="Matched by hand for the test"):
    r = maker.post(f"/api/bank/runs/{run_id}/matches", json={"gl": gl, "bank": bank, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def _lines(maker, run_id, **params):
    return maker.get(f"/api/bank/runs/{run_id}/lines", params=params).json()["items"]


def test_replace_bank_file_keeps_unchanged_manual_matches(tmp_path, login):
    maker = login("maker1")
    gl = [Gl("4060002001", "2026-08-03", -700, assignment="NOREF", text="ODD PAYMENT")]
    bank = [Bank("2026-08-06", "SOMETHING ELSE", -700.5, "")]  # 50 paise off and no reference: not matched
    run = _week(maker, tmp_path, "w1", gl, bank).json()
    open_ = _lines(maker, run["id"])
    _manual(maker, run["id"], [l["id"] for l in open_ if l["side"] == "sap"], [l["id"] for l in open_ if l["side"] == "bank"])
    # the bank sends the same week again with one more charge
    b2 = _upload(maker, "hdfc", write_hdfc(tmp_path / "w1b.xlsx", bank + [Bank("2026-08-07", "SMS CHARGES", -10, "")]))
    r = maker.post(f"/api/bank/runs/{run['id']}/files", json={"side": "bank", "upload_id": b2["id"]})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["id"] != run["id"] and new["counts"]["bank_lines"] == 2
    matches = maker.get(f"/api/bank/runs/{new['id']}/matches").json()["items"]
    assert [m["level"] for m in matches] == ["Manual"]  # the hand match survived the new file
    assert maker.get(f"/api/bank/runs/{run['id']}").status_code == 404  # the old id points to the new run


def test_delete_one_side_then_upload_it_again(tmp_path, login):
    maker = login("maker1")
    run = _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).json()
    r = maker.post(f"/api/bank/runs/{run['id']}/files", json={"side": "sap", "upload_id": None})
    assert r.status_code == 200, r.text
    no_sap = r.json()
    assert no_sap["counts"]["sap_lines"] == 0 and no_sap["uploads"]["sap"] is None
    g = _upload(maker, "sap_gl", write_gl(tmp_path / "again.xlsx", WEEK1_GL))
    r = maker.post(f"/api/bank/runs/{no_sap['id']}/files", json={"side": "sap", "upload_id": g["id"]})
    assert r.status_code == 200 and r.json()["counts"]["sap_matched"] == 1


def test_replacement_that_disagrees_with_earlier_weeks_asks_for_a_reset(tmp_path, login):
    maker = login("maker1")
    _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK)
    w2 = _week(maker, tmp_path, "w2", WEEK2_GL, WEEK2_BANK, opening=-1000).json()
    late = WEEK2_GL + [Gl("4060001099", "2026-08-06", -500, assignment="REF1099")]
    g = _upload(maker, "sap_gl", write_gl(tmp_path / "late.xlsx", late))
    r = maker.post(f"/api/bank/runs/{w2['id']}/files", json={"side": "sap", "upload_id": g["id"]})
    assert r.status_code == 409 and r.json()["detail"]["reset_from"] == "2026-08-06"
    assert maker.get(f"/api/bank/runs/{w2['id']}").status_code == 200  # nothing changed
    r = maker.post(f"/api/bank/runs/{w2['id']}/files", json={"side": "sap", "upload_id": g["id"], "reset_from": "2026-08-06"})
    assert r.status_code == 200, r.text
    assert (r.json()["period_start"], r.json()["period_end"]) == ("2026-08-03", "2026-08-12")


def test_open_items_show_as_lines_next_week_and_carry_forward_by_hand(tmp_path, login):
    maker = login("maker1")
    gl = WEEK1_GL + [Gl("4060001050", "2026-08-05", -900, assignment="REF1050")]
    w1 = _week(maker, tmp_path, "w1", gl, WEEK1_BANK).json()
    open_ids = [l["id"] for l in _lines(maker, w1["id"], side="sap")]
    assert len(open_ids) == 2
    r = maker.post(f"/api/bank/runs/{w1['id']}/carry-forward", json={"lines": open_ids, "comment": "mid-week"})
    assert r.status_code == 200, r.text
    progress = maker.get(f"/api/bank/runs/{w1['id']}").json()["reviews"]
    assert progress["needed"] == 0  # carried-forward lines need no decision this week

    w2 = _week(maker, tmp_path, "w2", [Gl("4060001060", "2026-08-11", -50, assignment="REF1060")], WEEK2_BANK[:1],
               opening=-1000)
    assert w2.status_code == 200, w2.text
    w2 = w2.json()
    carried = [l for l in _lines(maker, w2["id"], side="sap") if l.get("register_id") and not l.get("match_id")]
    # REF1002 was paid in week 2; REF1050 is still open and shows as a carried line
    assert [l["doc_no"] for l in carried] == ["4060001050"]
    assert carried[0]["carried_from"] == "week to 2026-08-07"
    assert "carry_forward" not in carried[0]  # needs a decision again in the week it reached
    bank_open = [l for l in _lines(maker, w2["id"], side="bank")]
    assert bank_open == []


def test_common_search_finds_both_sides(tmp_path, login):
    maker = login("maker1")
    run = _week(maker, tmp_path, "w1", WEEK1_GL, WEEK1_BANK).json()
    hits = _lines(maker, run["id"], state="all", q="REF1001")
    assert sorted(l["side"] for l in hits) == ["bank", "sap"]
    by_amount = _lines(maker, run["id"], state="all", q="2,000")
    assert [l["doc_no"] for l in by_amount] == ["4060001002"]
    by_name = _lines(maker, run["id"], state="all", q="vendor a")
    assert [l["side"] for l in by_name] == ["bank"]
