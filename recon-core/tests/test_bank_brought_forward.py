"""BRS with brought-forward items (the open items register). Synthetic data only."""

import pytest

from recon_core.bank.brs import age_bucket, month_end, summarize
from recon_core.bank.engine import reconcile_bank
from recon_core.bank.loaders import load_gl, load_statement
from recon_core.testing.bank_synthetic import Bank, Gl, write_gl, write_hdfc


@pytest.fixture
def run(tmp_path):
    def _run(name, gl_lines, bank_lines, **kwargs):
        gl = load_gl(write_gl(tmp_path / f"gl{name}.xlsx", gl_lines))
        bank = load_statement(write_hdfc(tmp_path / f"bank{name}.xlsx", bank_lines))
        return reconcile_bank(gl, bank, **kwargs)
    return _run


def open_side(result, side):
    return [{k: v for k, v in l.items() if k not in ("match_id", "level", "category", "proposed_entry")}
            for l in result.lines if l["side"] == side and not l.get("match_id")]


def test_month_end_and_ages():
    assert month_end("2026-02") == "2026-02-28" and month_end("2026-07") == "2026-07-31"
    assert age_bucket("2026-07-01", "2026-07-31") == "0-30 days"
    assert age_bucket("2026-05-31", "2026-07-31") == "61-90 days"
    assert age_bucket("2026-04-10", "2026-07-31") == "over 90 days"


def test_brought_forward_brs_equals_carrying_everything(run):
    june = run("6", [Gl("4060000100", "2026-06-10", -2000, check_no="054830"),
                     Gl("4060000101", "2026-06-12", -10, assignment="606120000001")],
               [Bank("2026-06-12", "NEFT", -10, "606120000001"), Bank("2026-06-30", "IMPS-UNKNOWN", -4500, "X1")])
    july = run("7", [Gl("4060000200", "2026-07-08", -20, assignment="607080000001"),
                     Gl("4060000201", "2026-07-30", -700, assignment="607300000009")],
               [Bank("2026-07-08", "NEFT", -20, "607080000001")],
               prior_open_items=open_side(june, "sap"), prior_bank_items=open_side(june, "bank"))
    everything = july.summary["brs"]

    own = [l for l in july.lines if not l.get("prior")]
    bf = [{"side": l["side"], "date": l["date"], "amount": l["amount"], "category": l["category"],
           "origin_month": l["date"][:7]} for l in july.lines if l.get("prior") and not l.get("match_id")]
    split = summarize(own, july.matches, bank_opening=july.bank.opening_paise, bank_closing=july.bank.closing_paise,
                      sap_opening=None, gl_totals_row=july.gl.totals_row_paise, brought_forward=bf, as_of="2026-07-31")
    assert split["brs"]["implied_sap_closing"] == everything["implied_sap_closing"]
    assert all(c["ok"] for c in split["controls"])
    assert (split["counts"]["sap_open"], split["counts"]["bf_sap"], split["counts"]["bf_bank"]) == (1, 1, 1)
    sap_bf = split["brs"]["brought_forward"]["sap"]
    assert sap_bf["amount"] == -200_000 and sap_bf["by_age"] == [{"age": "31-60 days", "lines": 1, "amount": -200_000}]
    assert split["brs"]["brought_forward"]["bank"]["by_month"] == [{"month": "2026-06", "lines": 1, "amount": -450_000}]
    assert split["brs"]["bank_movement"] == -2_000  # earlier statement lines are not July's movement


def test_earlier_months_rounding_stays_in_the_brs():
    from recon_core.bank.brs import summarize
    lines = [{"id": "G1", "side": "sap", "date": "2026-05-10", "amount": -1000, "match_id": None, "category": "x"}]
    plain = summarize(lines, [], bank_opening=0, bank_closing=0)["brs"]["implied_sap_closing"]
    carried = summarize(lines, [], bank_opening=0, bank_closing=0, earlier_match_differences=-22)["brs"]
    assert carried["implied_sap_closing"] == plain - 22 and carried["earlier_match_differences"] == -22


def test_set_aside_by_rule_and_by_hand_leaves_the_brs():
    from recon_core.bank.engine import apply_matches
    from recon_core.bank.settings import BankSettings, SetAsideRule
    s = BankSettings(set_aside_rules=(SetAsideRule("Cut-over", "date_before", "2026-04-01"),))
    lines = [
        {"id": "G1", "side": "sap", "date": "2026-03-31", "amount": 88_014_350_65, "doc_type": "BS"},   # cut-over
        {"id": "G2", "side": "sap", "date": "2026-04-30", "amount": -1_000, "doc_type": "KZ",
         "set_aside": {"reason": "Not needed", "by": "Maker"}},                                          # by hand
        {"id": "G3", "side": "sap", "date": "2026-04-30", "amount": -2_500, "doc_type": "KZ"},           # stays open
    ]
    apply_matches(lines, [], s)
    assert [l["category"].split(":")[0] for l in lines] == ["Set aside", "Set aside", "Payment in SAP, not yet debited by the bank"]
    summary = summarize(lines, [], bank_opening=0, bank_closing=0)
    assert summary["counts"]["sap_open"] == 1 and summary["counts"]["set_aside_sap"] == 2
    assert summary["brs"]["implied_sap_closing"] == -2_500  # set-aside lines are not in the BRS at all
    assert all(c["ok"] for c in summary["controls"])
    lines[0]["keep"] = True  # brought back: the rule no longer takes it
    apply_matches(lines, [], s)
    assert "set_aside" not in lines[0] and lines[1]["set_aside"]["reason"] == "Not needed"
