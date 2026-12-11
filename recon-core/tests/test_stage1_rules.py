"""Finance's value rules (Brand Placement, duration by rate type), the tab rules and the Final EMSIS file.
Synthetic data only."""

import fastexcel
import polars as pl
import pytest

from recon_core.revenue.final_emsis import FINAL_EMSIS_COLUMNS, fiscal_year, quarter, write_final_emsis
from recon_core.revenue.stage1 import DURATION_DIFF, LEGACY, MATCHED, reconcile_files
from recon_core.testing.synthetic import Row

BP_COMM = "Brand Placement on Radio Secondages_Marketing"
BP_DEAL = "BRAND PLACEMENT ON RADIO_MARKETING"


def status_of(result, key):
    return result.keys.filter(pl.col("key") == key)["status"][0]


def amount_of(result, side, key):
    return result.keys.filter(pl.col("key") == key)[f"{side}_paise"][0]


def test_brand_placement_net_zero_takes_er_net_on_both_sides(make_pair):
    obr = [Row(1, 0, "0", deal_type=BP_DEAL, er_net="1500.50"), Row(2, 0, "0", deal_type="Brand Placement on Radio_MMS", er_net="200")]
    emsis = [Row(1, 0, "0", deal_type=BP_DEAL, er_net="1500.50"), Row(2, 0, "0", deal_type="Brand Placement on Radio_MMS", er_net="200")]
    result = reconcile_files(*make_pair(obr, emsis))
    assert amount_of(result, "obr", "1&0") == amount_of(result, "emsis", "1&0") == 150_050
    assert amount_of(result, "emsis", "2&0") == 20_000
    adj = result.side_totals("emsis")["adjustments"]["brand_placement"]
    assert adj == {"rows": 2, "net_paise": 170_050}
    assert result.side_totals("emsis")["as_exported"]["net_paise"] == 0
    assert result.controls_ok


def test_brand_placement_rule_leaves_other_rows_alone(make_pair):
    rows = [
        Row(1, 0, "0", deal_type="Brand Promotion-Partner", er_net="900"),  # promotion, not placement
        Row(2, 0, "700", deal_type=BP_DEAL, er_net="900"),  # Net Amount is not 0
        Row(3, 0, "0", deal_type=BP_DEAL, er_net=""),  # nothing to take
        Row(4, 0, "0", comm_type=BP_COMM, deal_type="Airtime", er_net="900"),  # Comm Type Name alone is enough
    ]
    result = reconcile_files(*make_pair(rows, rows))
    assert amount_of(result, "obr", "1&0") == 0
    assert amount_of(result, "obr", "2&0") == 70_000
    assert amount_of(result, "obr", "3&0") == 0
    assert amount_of(result, "obr", "4&0") == 90_000
    assert result.side_totals("obr")["adjustments"]["brand_placement"]["rows"] == 1


def test_duration_only_counts_per_10_seconds_and_per_count(make_pair):
    obr = [Row(1, 0, "100", duration="30", rate_type="Rate / 10 Sec"), Row(1, 0, "50", duration="500000", rate_type="CPM"),
           Row(2, 0, "10", duration="3", rate_type="Rate / Count")]
    emsis = [Row(1, 0, "100", duration="30", rate_type="Rate / 10 Sec"), Row(1, 0, "50", duration="420000", rate_type="CPM"),
             Row(2, 0, "10", duration="3", rate_type="Rate / Count")]
    result = reconcile_files(*make_pair(obr, emsis))
    assert status_of(result, "1&0") == MATCHED  # impressions differ, but impressions are not seconds
    assert result.keys.filter(pl.col("key") == "1&0")["obr_duration_x100"][0] == 3_000
    assert result.side_totals("obr")["adjustments"]["duration_not_counted"] == {"rows": 1, "duration_x100": 50_000_000}
    assert result.controls_ok
    # The earlier logic compared every row, so the same files used to show a duration difference.
    assert status_of(reconcile_files(*make_pair(obr, emsis), logic=LEGACY), "1&0") == DURATION_DIFF


def test_in_house_rows_are_excluded(make_pair):
    obr = [Row(1, 0, "100"), Row(1, 0, "0", comm_type="In-House")]
    emsis = [Row(1, 0, "100"), Row(1, 0, "0", comm_type="In-House")]
    result = reconcile_files(*make_pair(obr, emsis))
    assert result.side_totals("emsis")["excluded_by_rule"]["In-House"]["rows"] == 1
    assert status_of(result, "1&0") == MATCHED


@pytest.mark.parametrize("month, fy, q", [("202604", "FY27", "Q1 FY27"), ("202606", "FY27", "Q1 FY27"),
                                          ("202610", "FY27", "Q3 FY27"), ("202701", "FY27", "Q4 FY27"),
                                          ("202703", "FY27", "Q4 FY27"), ("202704", "FY28", "Q1 FY28")])
def test_fiscal_year_and_quarter(month, fy, q):
    assert fiscal_year(month) == fy and quarter(month) == q


def test_final_emsis_layout_tabs_and_values(make_pair, tmp_path):
    obr = [Row(1, 0, "100", channel_id="5039"), Row(2, 0, "0", deal_type=BP_DEAL, er_net="250"),
           Row(3, 0, "40", channel_id="5087"), Row(4, 0, "60", channel_id="5090"), Row(5, 0, "9", deal_group="Gaana"),
           Row(6, 0, "70", duration="900", rate_type="CPM")]
    obr_path, emsis_path = make_pair(obr, obr)
    result = reconcile_files(obr_path, emsis_path)
    out = tmp_path / "final.xlsx"
    stats = write_final_emsis(result, emsis_path, out)
    book = fastexcel.read_excel(str(out))
    assert book.sheet_names == ["Final ZEMSIS119 report for Jun ", "Gaana", "BHD_QAR", "NJ", "Notes"]
    main = book.load_sheet("Final ZEMSIS119 report for Jun ", dtypes="string").to_polars()
    assert len(main.columns) == len(FINAL_EMSIS_COLUMNS) == 68
    assert main.columns[0] == "Sl.No." and main.columns[-1] == "Net Amount"  # A .. BP
    assert main["Sl.No."].to_list() == ["1", "2", "3"]
    assert set(main["FY"].to_list()) == {"FY27"} and set(main["Quarter"].to_list()) == {"Q1 FY27"}
    by_ro = {r["Release order"]: r for r in main.iter_rows(named=True)}
    assert by_ro["2"]["Net Amount"] == "250"  # filled from ER Net Amount
    assert by_ro["6"]["Seconds"] is None and by_ro["6"]["Duration"] == "900"  # CPM: no seconds
    assert by_ro["1"]["Seconds"] == "300"
    assert stats["tabs"]["BHD_QAR"]["rows"] == 1 and stats["tabs"]["NJ"]["rows"] == 1
    assert stats["brand_placement"] == {"rows": 1, "net_paise": 25_000}


def test_logic_round_trip_and_older_runs():
    from recon_core.revenue.stage1 import Logic

    assert Logic.from_json(Logic().to_json()) == Logic()
    assert Logic.from_json(None) == LEGACY
    v2 = {"version": 2, "brand_placement": True, "duration_rate_types": ["Rate / 10 Sec", "Rate / Count"]}
    assert Logic.from_json(v2).brand_placement_fields == ("comm_type", "deal_type")  # as those runs were made


def test_impossible_dates_are_kept_as_text():
    from datetime import datetime

    from recon_core.revenue.final_emsis import _typed

    assert _typed("2026-07-31 00:00:00") == datetime(2026, 7, 31)
    assert _typed("0000-00-00") == "0000-00-00"


def test_international_found_by_sourcing_station_not_playing_channel(make_pair):
    rows = [
        Row(1, 0, "40", channel_id="5039", source_channel="DOHA MIRCHIONE 89.6", currency="QAR"),  # plays in Delhi
        Row(2, 0, "60", channel_id="5039", source_channel="MIRCHI NEW JERSEY 92.7 FM", currency="USD"),
        Row(3, 0, "90", channel_id="5039", source_channel="CORPORATE MIRCHI", currency="USD"),  # Indian, billed in USD
    ]
    result = reconcile_files(*make_pair(rows, rows))
    excluded = result.side_totals("emsis")["excluded_by_rule"]
    assert excluded["Doha & Bahrain"]["rows"] == 1 and excluded["New Jersey"]["rows"] == 1
    assert status_of(result, "3&0") == MATCHED  # stays in the reco
    assert not [p for p in result.problems if "billed in INR" in p.message]


def test_international_row_in_inr_is_flagged(make_pair):
    rows = [Row(1, 0, "40", source_channel="BAHRAIN MIRCHI 104.2", currency="INR"), Row(2, 0, "10")]
    result = reconcile_files(*make_pair(rows, rows))
    warnings = [p.message for p in result.problems if "billed in INR" in p.message]
    assert len(warnings) == 2  # once per file
