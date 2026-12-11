"""The MIS columns of the final revenue file (Finance's Book7), filled from the masters.

In Finance's final file every row carries these columns; each one is a fixed lookup (checked on all 15,865
billing rows of July 2026, no conflicts):

- Frequency Code = the profit centre's first 6 characters; A-Basis = that frequency's station;
  A Sl.No., Classification - A, Top 8/27 Stations = the station's attributes
- Vertical Code = the 6th-7th digits after "P", as a number; Segment = the vertical's name
- B-Basis = the station of the row's Sales Team Name (e.g. NOIDA MIRCHI 98.3 FCT -> Delhi - (98.3));
  Classification-B = that station's classification
- Final Category = the RO Category Name's category, except for some RO categories ("Others", "School",
  "Local Govt bodies") where it depends on the advertiser
"""

from collections import Counter
from pathlib import Path

from recon_core.io.xlsx_reader import read_table
from recon_core.revenue.stage2 import Masters, decode_pc

MIS_COLUMNS = ("Segment", "Final Category", "B-Basis", "Classification-B", "Frequency Code", "A-Basis", "A Sl.No.",
               "Classification - A", "Top 8/27 Stations", "Vertical Code")
FINAL_FILE_HEADERS = ["Frequency Code", "A-Basis", "A Sl.No.", "Classification - A", "Top 8/27 Stations", "B-Basis",
                      "Classification-B", "Sales Team Name", "RO Category Name", "Final Category", "Adv ID", "Segment",
                      "Vertical Code", "Profit Center"]


def _number(text: str | None):
    text = (text or "").strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return int(text) if text.isdigit() else (text or None)


def override_key(ro_category: str, adv_id: str) -> str:
    return f"{(ro_category or '').strip()}|{(adv_id or '').strip()}"


def station_for(masters: Masters, name: str | None) -> str | None:
    """A station from what a tracker writes in B Basis: a station name ("Mumbai - (98.3)"), a sales team, or a
    channel name ("MUMBAI MIRCHI 98.3", the start of its sales teams' names). None when it cannot be told."""
    text = (name or "").strip()
    if not text:
        return None
    if text in masters.station_attrs or text in masters.frequencies.values():
        return text
    if text in masters.sales_team_stations:
        return masters.sales_team_stations[text]
    found = {s for team, s in masters.sales_team_stations.items() if team.upper().startswith(text.upper() + " ")}
    return found.pop() if len(found) == 1 else None


def mis_values(masters: Masters, profit_center: str | None, sales_team: str | None, ro_category: str | None,
               adv_id: str | None, b_basis: str | None = None) -> dict:
    """The MIS columns for one row. `b_basis` (a station name) wins over the Sales Team lookup: manual entry
    trackers carry it directly. Unknown codes give blanks."""
    decoded = decode_pc(profit_center)
    out = {c: None for c in MIS_COLUMNS}
    if decoded:
        station = masters.frequencies.get(decoded["frequency"])
        attrs = masters.station_attrs.get(station or "", {})
        out.update({"Frequency Code": decoded["frequency"], "A-Basis": station,
                    "A Sl.No.": _number(attrs.get("sl_no")), "Classification - A": attrs.get("classification") or None,
                    "Top 8/27 Stations": attrs.get("top") or None,
                    "Vertical Code": int(decoded["vertical"]) if decoded["vertical"].isdigit() else decoded["vertical"],
                    "Segment": masters.verticals.get(decoded["vertical"])})
    b_station = (station_for(masters, b_basis) or (b_basis or "").strip()
                 or masters.sales_team_stations.get((sales_team or "").strip()))
    if b_station:
        out["B-Basis"] = b_station
        out["Classification-B"] = masters.station_attrs.get(b_station, {}).get("classification") or None
    ro = (ro_category or "").strip()
    out["Final Category"] = (masters.final_category_overrides.get(override_key(ro, adv_id or ""))
                             or masters.final_categories.get(ro) or None)
    return out


def mis_masters_from_final_file(path: str | Path, base: Masters | None = None) -> tuple[Masters, dict]:
    """Seed the MIS lookups (and station names, verticals) from a previous final revenue file (Book7)."""
    frame = read_table(path, FINAL_FILE_HEADERS).frame
    base = base or Masters()
    get = lambda r, c: (r.get(c) or "").strip()  # noqa: E731

    frequencies: dict[str, Counter] = {}
    attrs: dict[str, Counter] = {}
    b_class: dict[str, Counter] = {}
    teams: dict[str, Counter] = {}
    verticals: dict[str, Counter] = {}
    categories: dict[str, Counter] = {}
    by_advertiser: dict[str, Counter] = {}
    for r in frame.iter_rows(named=True):
        freq, station = get(r, "Frequency Code"), get(r, "A-Basis")
        if freq and station:
            frequencies.setdefault(freq, Counter())[station] += 1
            attrs.setdefault(station, Counter())[(str(_number(get(r, "A Sl.No.")) or ""), get(r, "Classification - A"),
                                                  get(r, "Top 8/27 Stations"))] += 1
        b = get(r, "B-Basis")
        if b:
            b_class.setdefault(b, Counter())[get(r, "Classification-B")] += 1
            if get(r, "Sales Team Name"):
                teams.setdefault(get(r, "Sales Team Name"), Counter())[b] += 1
        vertical = str(_number(get(r, "Vertical Code")) or "")
        if vertical.isdigit() and get(r, "Segment"):
            verticals.setdefault(vertical.zfill(2), Counter())[get(r, "Segment")] += 1
        ro, final = get(r, "RO Category Name"), get(r, "Final Category")
        if ro and final:
            categories.setdefault(ro, Counter())[final] += 1
            by_advertiser.setdefault(override_key(ro, get(r, "Adv ID")), Counter())[final] += 1

    def top(counter: Counter):
        return counter.most_common(1)[0][0]

    conflicts = {"frequencies": sum(len(c) > 1 for c in frequencies.values()),
                 "stations": sum(len(c) > 1 for c in attrs.values()),
                 "sales_teams": sum(len(c) > 1 for c in teams.values()),
                 "advertiser_categories": sum(len(c) > 1 for c in by_advertiser.values())}
    station_attrs = {s: dict(zip(("sl_no", "classification", "top"), top(c))) for s, c in attrs.items()}
    for b, c in b_class.items():  # stations seen only as B-Basis (e.g. Catalyst)
        station_attrs.setdefault(b, {"sl_no": "", "classification": top(c), "top": ""})
    final_categories = {ro: top(c) for ro, c in categories.items()}
    overrides = {k: top(c) for k, c in by_advertiser.items() if top(c) != final_categories.get(k.split("|")[0])}

    masters = Masters(
        verticals={**base.verticals, **{v: top(c) for v, c in verticals.items()}},
        frequencies={**base.frequencies, **{f: top(c) for f, c in frequencies.items()}},
        locations=dict(base.locations), io_parents=dict(base.io_parents), manual_types=base.manual_types,
        system_types=base.system_types, child_io_suffixes=base.child_io_suffixes, child_io_types=base.child_io_types,
        station_attrs={**base.station_attrs, **station_attrs},
        sales_team_stations={**base.sales_team_stations, **{t: top(c) for t, c in teams.items()}},
        final_categories={**base.final_categories, **final_categories},
        final_category_overrides={**base.final_category_overrides, **overrides},
        other_adjustment_keywords=base.other_adjustment_keywords,
    )
    report = {"rows": frame.height, "stations": len(station_attrs), "sales_teams": len(teams),
              "final_categories": len(final_categories), "advertiser_overrides": len(overrides),
              "frequencies": len(frequencies), "conflicts": conflicts}
    return masters, report
