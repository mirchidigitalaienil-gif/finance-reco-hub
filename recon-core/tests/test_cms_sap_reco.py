"""CMS vs SAP GL reconciliation. Builds its own small sample files."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openpyxl import Workbook  # noqa: E402

from recon_core.bank import cms_reco as core  # noqa: E402
from recon_core.bank import sap_reco as sap  # noqa: E402

SAP_HEAD = ["Check Number From", "G/L Account", "Assignment", "Posting Date", "Document Number", "Document Header Text",
            "Posting Key", "Document Type", "Amount in Local Currency", "Offsetting Account", "G/L Acct Long Text",
            "Text", "Reference"]
CMS_HEAD = core.CMS_COLUMNS


def sap_row(date, amount, text="HDFC CMS PUNE", pk=40, assignment="1", doc="D1", header="", ref=""):
    return [None, 34201411, assignment, date, doc, header, pk, "CR", amount, 1, text, "", ref]


def cms_row(date, loc, amount, flag="C", entry="E1", **extra):
    row = dict.fromkeys(CMS_HEAD)
    row.update(entry_id=entry, entry_amount=amount, debit_credit_flag=flag, value_date=date, pickup_location=loc,
               number_of_instruments=1, instrument_amount=amount, **extra)
    return [row[h] for h in CMS_HEAD]


def write(path, head, rows, pre=0):
    wb = Workbook()
    ws = wb.active
    for i in range(pre):
        ws.append([f"junk {i}"])
    ws.append(head)
    for r in rows:
        ws.append(r)
    wb.save(path)


def run(tmp_path, sap_rows, cms_rows, config=None, pre=0, **kw):
    (tmp_path / "s").mkdir(exist_ok=True)
    (tmp_path / "c").mkdir(exist_ok=True)
    write(tmp_path / "s" / "sap.xlsx", SAP_HEAD, sap_rows, pre)
    write(tmp_path / "c" / "cms.xlsx", CMS_HEAD, cms_rows)
    return sap.run_folders(tmp_path / "s", tmp_path / "c", config or core.RecoConfig(date_order="auto"), **kw)


def row(r, date, loc, flag):
    s = r.summary
    hit = s[(s["Value Date"] == date) & (s["Location"] == loc) & (s["Normalized Flag"] == flag)]
    assert len(hit) == 1, s
    return hit.iloc[0]


def test_text_location_parsing():
    assert sap.sap_text_location("HDFC CMS PUNE") == "PUNE"
    assert sap.sap_text_location("HDFC CMS DELHI - DAR") == "DELHI"
    assert sap.sap_text_location("HDFC CMS JAMMU - 00600310002330") == "JAMMU"
    assert sap.sap_text_location("HDFC CMS-SRINAGAR-0060031000230") == "SRINAGAR"
    assert sap.sap_text_location("HDFC CMS - COCHIN") == "COCHIN"
    assert sap.sap_text_location("YASH COMMUNICATION") == ""


def test_us_dates_detected_and_match(tmp_path):
    r = run(tmp_path, [sap_row("11/13/2026", "1,000.00")], [cms_row("11/13/2026", "Pune", "1000")])
    assert row(r, "2026-11-13", "PUNE", "CREDIT")["Status"] == "Matched"


def test_ambiguous_dates_read_as_month_first_when_other_rows_prove_it(tmp_path):
    r = run(tmp_path, [sap_row("11/2/2026", 500), sap_row("11/13/2026", 5)],
            [cms_row("11/2/2026", "Pune", 500), cms_row("11/13/2026", "Pune", 5, entry="E2")])
    assert row(r, "2026-11-02", "PUNE", "CREDIT")["Status"] == "Matched"


def test_posting_keys_and_negative_amounts_are_separate_flags(tmp_path):
    sap_rows = [sap_row("11/14/2026", 100, pk=40), sap_row("11/14/2026", -100, pk=50, header="X", assignment="A")]
    cms_rows = [cms_row("11/14/2026", "Pune", 100, "C"), cms_row("11/14/2026", "Pune", 100, "D", entry="E2")]
    r = run(tmp_path, sap_rows, cms_rows)
    assert row(r, "2026-11-14", "PUNE", "CREDIT")["Status"] == "Matched"
    assert row(r, "2026-11-14", "PUNE", "DEBIT")["Status"] == "Matched"  # bounce line: PK50, negative, no location text


def test_bounce_line_borrows_location_from_linked_line(tmp_path):
    sap_rows = [sap_row("11/26/2026", 71932, "HDFC CMS VIJAYWADA", assignment="60442589"),
                sap_row("11/26/2026", -71932, "YALAMANCHILI HOSPITALS", pk=50, assignment="60442589")]
    r = run(tmp_path, sap_rows, [], config=core.RecoConfig(date_order="auto"))
    assert set(r.bank["location"]) == {"VIJAYWADA"}
    assert list(r.bank["location_source"]) == ["text", "linked"]


def test_unlinked_line_is_corporate_and_reported(tmp_path):
    r = run(tmp_path, [sap_row("11/26/2026", -5, "SOME CUSTOMER", pk=50, assignment="Z")], [])
    assert r.bank["location"].iloc[0] == "CORPORATE"
    assert any("no derivable location" in w for w in r.warnings)


def test_auto_alias_prefix_and_brackets(tmp_path):
    sap_rows = [sap_row("11/15/2026", 10, "HDFC CMS KANPUR"), sap_row("11/15/2026", 20, "HDFC CMS PUNE")]
    cms_rows = [cms_row("11/15/2026", "Kanpur  UP 208 001", 10), cms_row("11/15/2026", "PUNE (NON JCBK BK) MAH", 20, entry="E2")]
    r = run(tmp_path, sap_rows, cms_rows)
    assert (r.summary["Status"] == "Matched").all()
    assert "Auto location aliases applied" in set(r.diagnostics["Section"])
    r = run(tmp_path, sap_rows, cms_rows, auto_alias=False)
    assert (r.summary["Status"] != "Matched").any()


def test_manual_alias_for_different_names(tmp_path):
    sap_rows = [sap_row("11/15/2026", 10, "HDFC CMS KOLKATA")]
    cms_rows = [cms_row("11/15/2026", "Calcutta", 10)]
    assert run(tmp_path, sap_rows, cms_rows).summary["Status"].iloc[0] != "Matched"
    r = run(tmp_path, sap_rows, cms_rows, core.RecoConfig(date_order="auto", location_aliases={"Calcutta": "Kolkata"}))
    assert r.summary["Status"].tolist() == ["Matched"]


def test_labels_and_statuses_say_sap(tmp_path):
    r = run(tmp_path, [sap_row("11/15/2026", 10, "HDFC CMS GOA")], [cms_row("11/15/2026", "Pune", 10)])
    assert "SAP Total" in r.summary.columns and "Bank Total" not in r.summary.columns
    assert set(r.summary["Status"]) == {"SAP Only", "CMS Only"}
    assert "Locations only in SAP" in set(r.diagnostics["Section"])


def test_mangled_entry_ids_are_not_treated_as_repeats(tmp_path):
    cms_rows = [cms_row("11/15/2026", "Pune", 10, entry="2.61102E+11"), cms_row("11/15/2026", "Pune", 20, entry="2.61102E+11")]
    r = run(tmp_path, [sap_row("11/15/2026", 30)], cms_rows, core.RecoConfig(date_order="auto",
                                                                              cms_amount_mode="entry_amount_deduped"))
    assert row(r, "2026-11-15", "PUNE", "CREDIT")["Status"] == "Matched"
    assert any("mangled" in w for w in r.warnings)


def test_metadata_rows_and_excel_output(tmp_path):
    from openpyxl import load_workbook
    r = run(tmp_path, [sap_row("11/15/2026", 10)], [cms_row("11/15/2026", "Pune", 10)], pre=4)
    wb = load_workbook(core.write_excel(r, tmp_path / "o.xlsx"))
    assert wb.sheetnames == ["Location_Date_Summary", "Summary_View_Credits", "Exceptions_To_Review", "Location_Period_Summary", "Diagnostics",
                             "SAP_Normalized",
                             "CMS_Normalized"]


def test_period_view_cancels_timing_differences(tmp_path):
    sap_rows = [sap_row("11/14/2026", 100), sap_row("11/20/2026", 50, assignment="2")]
    cms_rows = [cms_row("11/15/2026", "Pune", 100), cms_row("11/20/2026", "Pune", 50, entry="E2"),
                cms_row("11/21/2026", "Goa", 7, entry="E3")]
    r = run(tmp_path, sap_rows, cms_rows)
    assert (r.summary["Status"] != "Matched").sum() == 3  # 14th SAP only, 15th CMS only, Goa
    p = r.period.set_index(["Location", "Normalized Flag"])
    assert p.loc[("PUNE", "CREDIT"), "Status"] == "Matched"
    assert p.loc[("PUNE", "CREDIT"), "Dates Matched"] == 1 and p.loc[("PUNE", "CREDIT"), "Dates With Differences"] == 2
    assert p.loc[("GOA", "CREDIT"), "Status"] == "CMS Only"


def test_period_view_flags_real_variance_and_is_in_workbook(tmp_path):
    from openpyxl import load_workbook
    r = run(tmp_path, [sap_row("11/14/2026", 100)], [cms_row("11/15/2026", "Pune", 90)])
    row_ = r.period.iloc[0]
    assert row_["Status"] == "Amount Mismatch" and row_["Variance"] == 10
    assert "Location_Period_Summary" in load_workbook(core.write_excel(r, tmp_path / "o.xlsx")).sheetnames


def test_cms_clean_location_column_is_preferred(tmp_path):
    head = CMS_HEAD
    r1 = dict.fromkeys(head)
    r1.update(entry_id="E1", entry_amount=10, debit_credit_flag="C", value_date="11/15/2026",
              pickup_location="Calcutta", Location="Kolkata", number_of_instruments=1)
    r2 = dict.fromkeys(head)
    r2.update(entry_id="E2", entry_amount=5, debit_credit_flag="C", value_date="11/15/2026",
              pickup_location="Pune (MICR) MAH", Location=None, number_of_instruments=1)
    (tmp_path / "s").mkdir()
    (tmp_path / "c").mkdir()
    write(tmp_path / "s" / "sap.xlsx", SAP_HEAD, [sap_row("11/15/2026", 10, "HDFC CMS KOLKATA"),
                                                  sap_row("11/15/2026", 5, "HDFC CMS PUNE")])
    write(tmp_path / "c" / "cms.xlsx", head, [[r[h] for h in head] for r in (r1, r2)])
    r = sap.run_folders(tmp_path / "s", tmp_path / "c", core.RecoConfig(date_order="auto"))
    assert (r.summary["Status"] == "Matched").all()
    assert set(r.cms["raw_location"]) == {"Kolkata", "Pune (MICR) MAH"}


def test_sap_amount_header_and_one_workbook_for_both_sides(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "SAP GL DUMP"
    ws.append([h if h != "Amount in Local Currency" else "Amount" for h in SAP_HEAD])
    ws.append(sap_row("11/15/2026", 10, "HDFC CMS PUNE"))
    c = wb.create_sheet("STATEMENT")
    c.append(CMS_HEAD)
    c.append(cms_row("11/15/2026", "Pune", 10))
    for side in ("s", "c"):
        (tmp_path / side).mkdir()
        wb.save(tmp_path / side / "book.xlsx")
    r = sap.run_folders(tmp_path / "s", tmp_path / "c", core.RecoConfig(date_order="auto"))
    assert r.summary["Status"].tolist() == ["Matched"]


def test_summary_view_is_credits_only(tmp_path):
    sap_rows = [sap_row("11/14/2026", 100), sap_row("11/14/2026", -40, "X", pk=50, assignment="Q"),
                sap_row("11/20/2026", 7, "HDFC CMS GOA", assignment="2")]
    cms_rows = [cms_row("11/14/2026", "Pune", 100), cms_row("11/14/2026", "Pune", 40, "D", entry="E2"),
                cms_row("11/20/2026", "Goa", 5, entry="E3"), cms_row("11/20/2026", "Goa", 5, "C", entry="E4")]
    v = core.pivot_view(run(tmp_path, sap_rows, cms_rows).summary, "SAP")
    assert list(v.columns) == ["Location", "Value Date", "SAP Total", "CMS Total"]
    assert v["Location"].tolist() == ["GOA", "PUNE", "Grand Total"]  # one row per credit group, no debit rows
    assert v.iloc[0]["SAP Total"] == 7 and v.iloc[0]["CMS Total"] == 10
    last = v.iloc[-1]
    assert last["SAP Total"] == 107 and last["CMS Total"] == 110  # the 40 debit is left out
    both = core.pivot_view(run(tmp_path, sap_rows, cms_rows).summary, "SAP", flags=("DEBIT", "CREDIT"))
    assert both.iloc[-1]["SAP Total"] == 147


def test_date_order_parser():
    assert core.parse_date("11/2/2026", "MDY") == "2026-11-02"
    assert core.parse_date("11/2/2026", "DMY") == "2026-02-11"
    assert core.detect_date_order(["11/13/2026", "1/2/2026"]) == "MDY"
    assert core.detect_date_order(["13/11/2026"]) == "DMY"
    assert core.detect_date_order(["1/2/2026"]) is None
