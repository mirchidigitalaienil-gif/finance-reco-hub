import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from recon_core.rules import Rule
from recon_core.revenue.stage1 import (
    AMOUNT_DIFF,
    DURATION_DIFF,
    MATCHED,
    ONLY_EMSIS,
    ONLY_OBR,
    ROUNDING,
    RunBlocked,
    reconcile_files,
)
from recon_core.testing.synthetic import Row, random_pair


def status_of(result, key):
    return result.keys.filter(pl.col("key") == key)["status"][0]


def test_each_status(make_pair):
    obr = [
        Row(1, 0, "100.00"), Row(1, 0, "50.00"),        # split lines, same total -> matched
        Row(2, 0, "1000.00"),                            # off by 0.40 -> rounding
        Row(3, 0, "5000.00"),                            # off by 250 -> amount difference
        Row(4, 0, "700.00", duration="300"),             # same amount, other duration
        Row(5, 0, "10.00"),                              # only in OBR
        Row(0, 41999, "830000.00"),                      # agreement-only key
    ]
    emsis = [
        Row(1, 0, "150.00", duration="600"),
        Row(2, 0, "1000.40"),
        Row(3, 0, "5250.00"),
        Row(4, 0, "700.00", duration="240"),
        Row(6, 0, "20.00"),                              # only in EMSIS
        Row(0, 41999, "830000.00"),
    ]
    result = reconcile_files(*make_pair(obr, emsis))
    assert status_of(result, "1&0") == MATCHED
    assert status_of(result, "2&0") == ROUNDING
    assert status_of(result, "3&0") == AMOUNT_DIFF
    assert status_of(result, "4&0") == DURATION_DIFF
    assert status_of(result, "5&0") == ONLY_OBR
    assert status_of(result, "6&0") == ONLY_EMSIS
    assert status_of(result, "0&41999") == MATCHED
    assert result.controls_ok


def test_tolerance_is_configurable(make_pair):
    paths = make_pair([Row(2, 0, "1000.00")], [Row(2, 0, "1005.00")])
    assert status_of(reconcile_files(*paths), "2&0") == ROUNDING
    assert status_of(reconcile_files(*paths, tolerance_paise=100), "2&0") == AMOUNT_DIFF


def test_exclusion_rules_first_match_wins(make_pair):
    obr = [
        Row(1, 0, "100", deal_group="gaana"),                         # case-insensitive
        Row(2, 0, "200", deal_group="BRAND LICENSING"),
        Row(3, 0, "300", gl_account="24000601"),
        Row(4, 0, "400", channel_id="5090"),
        Row(5, 0, "500", deal_group="Gaana", channel_id="5088"),     # Gaana wins (listed first)
        Row(6, 0, "600"),
    ]
    result = reconcile_files(*make_pair(obr, [Row(6, 0, "600")]))
    by_rule = result.side_totals("obr")["excluded_by_rule"]
    assert by_rule["Gaana"] == {"rows": 2, "net_paise": 60000}
    assert by_rule["Brand licensing"]["rows"] == 1
    assert by_rule["Deferred revenue"]["rows"] == 1
    assert by_rule["New Jersey"]["rows"] == 1
    assert result.keys["key"].to_list() == ["6&0"]


def test_custom_rules_replace_defaults(make_pair):
    rules = [Rule("Marketing deals", "deal_group", "equals", ("Marketing",))]
    obr = [Row(1, 0, "100", deal_group="Marketing"), Row(2, 0, "50", deal_group="Gaana")]
    result = reconcile_files(*make_pair(obr, [Row(2, 0, "50", deal_group="Gaana")]), rules=rules)
    assert result.side_totals("obr")["excluded_by_rule"] == {"Marketing deals": {"rows": 1, "net_paise": 10000}}
    assert status_of(result, "2&0") == MATCHED


def test_rows_without_key_are_listed_not_dropped(make_pair):
    obr = [Row(1, 0, "100"), Row(0, 0, "2600000.00")]
    result = reconcile_files(*make_pair(obr, [Row(1, 0, "100")]))
    missing = result.side_totals("obr")["missing_id"]
    assert missing == {"rows": 1, "net_paise": 260000000, "duration_x100": 30000}
    assert any("no Release Order" in p.message for p in result.problems)
    assert result.controls_ok


def test_month_mismatch_blocks_the_run(make_pair):
    paths = make_pair([Row(1, 0, "1")], [Row(1, 0, "1", year_month="202605")])
    with pytest.raises(RunBlocked, match="Month mismatch"):
        reconcile_files(*paths)


def test_two_months_in_one_file_blocks_the_run(make_pair):
    paths = make_pair([Row(1, 0, "1"), Row(2, 0, "1", year_month="202605")], [Row(1, 0, "1")])
    with pytest.raises(RunBlocked, match="more than one month"):
        reconcile_files(*paths)


def test_credit_notes_net_off(make_pair):
    obr = [Row(1, 0, "1000.00"), Row(1, 0, "-250.00")]
    result = reconcile_files(*make_pair(obr, [Row(1, 0, "750.00", duration="600")]))
    assert status_of(result, "1&0") == MATCHED


def test_random_pair_controls_and_counts(make_pair):
    obr, emsis = random_pair(seed=11, keys=80)
    result = reconcile_files(*make_pair(obr, emsis))
    assert result.controls_ok
    counts = result.status_summary()
    assert sum(s["keys"] for s in counts.values()) == result.keys.height
    assert counts[ONLY_EMSIS]["keys"] >= 1


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(min_value=0, max_value=10_000), st.integers(min_value=5, max_value=40))
def test_controls_always_tie(make_pair, seed, keys):
    obr, emsis = random_pair(seed=seed, keys=keys)
    result = reconcile_files(*make_pair(obr, emsis))
    assert result.controls_ok
    gap = result.side_totals("obr")["included"]["net_paise"] - result.side_totals("emsis")["included"]["net_paise"]
    assert gap == int(result.keys["gap_paise"].sum())
