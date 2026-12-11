"""Any bank's statement through the API: map a new layout once, then it is recognised. Synthetic data only."""

from sqlalchemy import text

from app.db import get_engine
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc, write_statement

GL = [
    Gl("4060005231", "2026-08-04", -15000, assignment="608049988468"),
    Gl("4060005300", "2026-08-05", 2500.5, assignment="N123456789", doc_type="DZ"),
    Gl("4060005301", "2026-08-06", -1600, check_no="54829", assignment="4060005301"),
]
LINES = [
    Bank("2026-08-04", "4060005231-04 08 2026-ICICECUR", -15000, "608049988468"),
    Bank("2026-08-05", "NEFT CR-ACME LTD", 2500.5, "N123456789"),
    Bank("2026-08-06", "CHQ PAID 54829", -1600, "54829"),
    Bank("2026-08-31", "INT.CR", 12.34, ""),
]


def upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def mapped_icici(maker, tmp_path, name="icici.xlsx"):
    """Upload an ICICI-style statement and save its layout as detected."""
    up = upload(maker, "bank_statement", write_statement(tmp_path / name, LINES, "icici", opening=50000))
    found = maker.get(f"/api/bank/layouts/detect/{up['id']}").json()
    r = maker.post("/api/bank/layouts", json={"upload_id": up["id"], "columns": found["columns"],
                                              "name": "ICICI corporate statement", "bank": "ICICI"})
    assert r.status_code == 200, r.text
    return r.json()


def test_new_layout_is_mapped_once_then_recognised(tmp_path, login):
    maker = login("maker1")
    first = upload(maker, "bank_statement", write_statement(tmp_path / "icici.xlsx", LINES, "icici", opening=50000))
    assert first["needs_layout"] and not first["ok"] and first["layout"] is None and first["rows"] == 0

    found = maker.get(f"/api/bank/layouts/detect/{first['id']}").json()
    by_role = {role: found["headers"][c] for role, c in found["columns"].items()}
    assert by_role["debit"] == "Withdrawal Amount (INR )" and by_role["credit"] == "Deposit Amount (INR )"
    assert found["header_row"] == 5 and len(found["sample"]) == 4

    # Debit and credit the wrong way round: the balance check catches it and the layout cannot be saved.
    swapped = dict(found["columns"], debit=found["columns"]["credit"], credit=found["columns"]["debit"])
    preview = maker.post("/api/bank/layouts/preview", json={"upload_id": first["id"], "columns": swapped}).json()
    assert not preview["ok"] and "running balance does not follow" in preview["problems"][0]["message"]
    refused = maker.post("/api/bank/layouts", json={"upload_id": first["id"], "columns": swapped,
                                                    "name": "Wrong", "bank": "ICICI"})
    assert refused.status_code == 422

    good = maker.post("/api/bank/layouts/preview", json={"upload_id": first["id"], "columns": found["columns"]}).json()
    assert good["ok"] and good["rows"] == 4 and good["opening_paise"] == 5_000_000
    assert good["layout"]["balance_mode"] == "per_row" and good["lines"][1]["amount"] == 250050

    saved = maker.post("/api/bank/layouts", json={"upload_id": first["id"], "columns": found["columns"],
                                                  "name": "ICICI corporate statement", "bank": "ICICI"}).json()
    assert saved["upload"]["ok"] and saved["upload"]["rows"] == 4 and saved["upload"]["month"] == "202608"
    assert saved["upload"]["layout"]["bank"] == "ICICI"

    # Next month's file in the same layout needs no mapping.
    again = upload(maker, "bank_statement", write_statement(tmp_path / "icici2.xlsx", LINES[:3], "icici"))
    assert again["ok"] and not again["needs_layout"] and again["layout"]["id"] == saved["layout"]["id"]

    with get_engine().connect() as conn:
        actions = [r[0] for r in conn.execute(text("select action from audit_log order by id"))]
    assert "statement_layout_created" in actions


def test_run_uses_the_layout_and_keeps_a_snapshot(tmp_path, login):
    maker = login("maker1")
    saved = mapped_icici(maker, tmp_path)
    gl = upload(maker, "sap_gl", write_gl(tmp_path / "gl.xlsx", GL))
    r = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": saved["upload"]["id"],
                                           "account": "ICICI 1234"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["bank"] == "ICICI" and run["controls_ok"]
    assert run["counts"]["sap_open"] == 0 and run["counts"]["bank_open"] == 1  # only the interest is open
    with get_engine().connect() as conn:
        snapshot = conn.execute(text("select layout from bank_runs where id = :i"), {"i": run["id"]}).scalar_one()
    assert snapshot["bank"] == "ICICI" and snapshot["balance_mode"] == "per_row"


def test_unmapped_statement_cannot_start_a_run(tmp_path, login):
    maker = login("maker1")
    statement = upload(maker, "bank_statement", write_statement(tmp_path / "axis.csv", LINES, "axis"))
    gl = upload(maker, "sap_gl", write_gl(tmp_path / "gl.xlsx", GL))
    r = maker.post("/api/bank/runs", json={"weekly": False, "sap_upload_id": gl["id"], "bank_upload_id": statement["id"],
                                           "account": "AXIS 1"})
    assert r.status_code == 409 and "Map the bank statement" in r.json()["detail"]


def test_hdfc_statement_is_recognised_as_built_in(tmp_path, login):
    maker = login("maker1")
    up = upload(maker, "bank_statement", write_hdfc(tmp_path / "hdfc.xlsx", LINES))
    assert up["ok"] and up["layout"]["code"] == "hdfc" and up["rows"] == 4
    legacy = upload(maker, "hdfc", write_hdfc(tmp_path / "hdfc2.xlsx", LINES))
    assert legacy["ok"] and legacy["layout"]["code"] == "hdfc" and not legacy["needs_layout"]


def test_only_admins_retire_layouts(tmp_path, login):
    maker = login("maker1")
    saved = mapped_icici(maker, tmp_path)
    code = saved["layout"]["code"]
    assert maker.put(f"/api/bank/layouts/{code}", json={"active": False}).status_code == 403
    admin = login("admin1")
    retired = admin.put(f"/api/bank/layouts/{code}", json={"active": False, "note": "bank changed its export"}).json()
    assert retired["version"] == 2 and not retired["active"]
    listed = {l["code"]: l for l in maker.get("/api/bank/layouts").json()["items"]}
    assert set(listed) == {"hdfc", code} and not listed[code]["active"]
    # A retired layout is no longer recognised: the next file asks to be mapped again.
    up = upload(maker, "bank_statement", write_statement(tmp_path / "icici3.xlsx", LINES, "icici"))
    assert up["needs_layout"]


def test_file_that_is_not_a_statement_is_refused(tmp_path, login):
    maker = login("maker1")
    path = tmp_path / "notes.csv"
    path.write_text("hello,world\n1,2\n", encoding="utf-8")
    with open(path, "rb") as handle:
        r = maker.post("/api/uploads", data={"source": "bank_statement"}, files={"file": ("notes.csv", handle)})
    assert r.status_code == 422 and "column headings" in r.json()["detail"]
