"""Finance's value rules through the API, the Final EMSIS download and the B-Basis list. Synthetic data only."""

import io

import openpyxl
import pytest
from sqlalchemy import text

from app.db import _session_factory, get_engine
from app.services.revenue import _FIRST_DEFAULTS, _SECOND_DEFAULTS, active_rule_set, upgrade_default_rules
from app.models import RuleSet
from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, write_report

BP = "BRAND PLACEMENT ON RADIO_MMS"  # Deal type Name


def _upload(client, source, path):
    with open(path, "rb") as handle:
        r = client.post("/api/uploads", data={"source": source}, files={"file": (path.name, handle, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def run(tmp_path, login):
    rows = [Row(1, 0, "100.00"), Row(2, 0, "0", deal_type=BP, er_net="2500"), Row(3, 0, "40", channel_id="5087"),
            Row(4, 0, "0", comm_type="In-House"), Row(5, 0, "70", duration="900", rate_type="CPM")]
    maker = login("maker1")
    obr = _upload(maker, "obr", write_report(tmp_path / "obr.xlsx", OBR, rows))
    emsis = _upload(maker, "emsis", write_report(tmp_path / "emsis.xlsx", EMSIS, rows))
    r = maker.post("/api/revenue/runs", json={"obr_upload_id": obr["id"], "emsis_upload_id": emsis["id"]})
    assert r.status_code == 200, r.text
    return maker, r.json()


def test_rules_are_applied_and_recorded(run):
    maker, created = run
    sides = created["summary"]["sides"]
    assert sides["emsis"]["adjustments"]["brand_placement"] == {"rows": 1, "net_paise": 250_000}
    assert sides["emsis"]["adjustments"]["duration_not_counted"]["rows"] == 1
    assert set(sides["emsis"]["excluded_by_rule"]) == {"In-House", "Doha & Bahrain"}
    assert created["summary"]["logic"]["brand_placement"] is True
    rows = maker.get(f"/api/revenue/runs/{created['id']}/keys/2%260").json()["rows"]["emsis"]
    assert rows[0]["bp_filled"] and rows[0]["net_paise"] == 250_000 and rows[0]["net_file_paise"] == 0


def test_final_emsis_download(run):
    maker, created = run
    r = maker.get(f"/api/revenue/runs/{created['id']}/final-emsis")
    assert r.status_code == 200
    assert r.headers["content-disposition"].endswith('Final ZEMSIS119 Jun 2026 run1.xlsx"')
    book = openpyxl.load_workbook(io.BytesIO(r.content))
    assert book.sheetnames == ["Final ZEMSIS119 report for Jun ", "Gaana", "BHD_QAR", "Notes"]
    main = book["Final ZEMSIS119 report for Jun "]
    headers = [c.value for c in main[1]]
    assert len(headers) == 68 and headers[0] == "Sl.No." and headers[-1] == "Net Amount"
    net = {row[8]: row[-1] for row in main.iter_rows(min_row=2, values_only=True)}  # Release order -> Net Amount
    assert net[2] == 2500
    with get_engine().connect() as conn:
        actions = [a for (a,) in conn.execute(text("select action from audit_log order by id"))]
    assert "final_emsis_downloaded" in actions


def test_runs_made_before_the_rules_keep_their_logic(run):
    maker, created = run
    with get_engine().begin() as conn:  # a run stored before the rules has no "logic" in its summary
        conn.execute(text("update runs set summary = summary - 'logic' where id = :i"), {"i": created["id"]})
    r = maker.get(f"/api/revenue/runs/{created['id']}/final-emsis")
    assert r.status_code == 200
    book = openpyxl.load_workbook(io.BytesIO(r.content))
    net = {row[8]: row[-1] for row in book["Final ZEMSIS119 report for Jun "].iter_rows(min_row=2, values_only=True)}
    assert net[2] == 0  # rebuilt the way it was made: no Brand Placement fill
    notes = [row for row in book["Notes"].iter_rows(values_only=True)]
    assert ("Logic", "earlier logic (run made before the rules)", None) in notes


def test_old_default_rules_are_upgraded_once():
    with _session_factory()() as db:
        db.add(RuleSet(module="revenue_stage1", version=1, rules=_FIRST_DEFAULTS, note="first defaults"))
        db.commit()
        upgraded = upgrade_default_rules(db)
        assert upgraded is not None and upgraded.version == 2
        assert [r["name"] for r in active_rule_set(db).rules] == [
            "Gaana", "In-House", "Brand licensing", "Deferred revenue", "Doha & Bahrain", "New Jersey"]
        assert upgrade_default_rules(db) is None  # already current, or edited by an admin


def test_rules_page_lists_what_is_always_applied(login):
    info = login("maker1").get("/api/revenue/rules").json()
    assert [a["name"] for a in info["always_applied"]] == ["Brand Placement", "Duration"]



def test_second_defaults_move_to_sourcing_station():
    with _session_factory()() as db:
        db.add(RuleSet(module="revenue_stage1", version=1, rules=_SECOND_DEFAULTS, note="second defaults"))
        db.commit()
        upgraded = upgrade_default_rules(db)
        assert upgraded is not None and "sourcing station" in upgraded.note
        fields = {r["name"]: r["field"] for r in active_rule_set(db).rules}
        assert fields["Doha & Bahrain"] == fields["New Jersey"] == "source_channel"
