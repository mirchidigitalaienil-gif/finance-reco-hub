"""CMS folder vs SAP GL extract reconciliation. Reuses the bank-vs-CMS engine in cms_reco.

SAP side (one row per GL line): Posting Date, Amount in Local Currency, Posting Key, "G/L Acct Long Text"
(e.g. "HDFC CMS PUNE"), plus Assignment / Document Header Text / Reference.

* date      = Posting Date (CMS side: value_date). Month/day order is detected per file when date_order="auto".
* location  = the text after "HDFC CMS" in G/L Acct Long Text ("HDFC CMS DELHI - DAR" -> DELHI). Lines without it
              (cheque-bounce lines carry the customer name) borrow the location of other lines that share their
              Assignment / Document Header Text / Reference; failing that they are CORPORATE.
* flag      = Posting Key through SAP_PK_MAP (40 -> CREDIT, 50 -> DEBIT: the CMS-side meaning); amount = abs().
* places     = brackets removed ("PUNE (NON JCBK ...) MAH"); when one side's name starts with the other side's
              ("KANPUR UP 208 001" / "KANPUR") it is mapped automatically. Other differences need location_aliases.
"""

from __future__ import annotations

import re
from collections import Counter

import pandas as pd

from . import cms_reco as core
from .cms_reco import CREDIT, DEBIT, RecoConfig, RecoResult, normalize_location

SAP_PK_MAP: dict[str, str] = {"40": CREDIT, "50": DEBIT}
SAP_COLUMNS = ["G/L Account", "Assignment", "Posting Date", "Document Number", "Posting Key", "Document Type",
               "Amount in Local Currency", "Offsetting Account", "G/L Acct Long Text", "Text",
               "Document Header Text", "Reference"]
LINK_COLUMNS = ["Assignment", "Document Header Text", "Reference"]


def read_sap_file(path, sheets: list[str] | None = None):
    """Amount may be headed 'Amount in Local Currency' (SAP dump) or just 'Amount' (team working file)."""
    try:
        return core.read_table(core.Path(path), ["Posting Date", "Amount in Local Currency"], SAP_COLUMNS, {}, sheets)
    except core.ReadProblem as first:
        try:
            return core.read_table(core.Path(path), ["Posting Date", "Amount"], SAP_COLUMNS,
                                   {"Amount": "Amount in Local Currency"}, sheets)
        except core.ReadProblem:
            raise first


def clean_place(value) -> str:
    """Drop (bracketed) text, including a bracket that is never closed: 'PUNE (NON JCBK) MAH' -> 'PUNE MAH'."""
    if core._blank(value):
        return ""
    text = re.sub(r"\([^)]*\)?", " ", str(value))
    return re.sub(r"\s+", " ", text).strip()


def sap_text_location(long_text) -> str:
    """'HDFC CMS DELHI - DAR' -> 'DELHI'; '' when the text is not an 'HDFC CMS <place>' text."""
    if core._blank(long_text):
        return ""
    m = re.match(r"\s*HDFC\s+CMS\s*[-–]?\s*(.*)$", str(long_text).upper())
    if not m:
        return ""
    return re.split(r"\s*-\s*", m.group(1).strip(" -"))[0].strip()


def sap_locations(raw: pd.DataFrame) -> tuple[list[str], list[str]]:
    """-> (location text per row, how it was found: 'text' | 'linked' | 'none')."""
    direct = [sap_text_location(v) for v in raw["G/L Acct Long Text"]]
    learned: dict[str, Counter] = {}
    for col in LINK_COLUMNS:
        for key, place in zip(raw[col], direct):
            key = "" if core._blank(key) else str(key).strip().upper()
            if key and place:
                learned.setdefault(key, Counter())[place] += 1
    out, how = [], []
    for i, place in enumerate(direct):
        if place:
            out.append(place), how.append("text")
            continue
        found = ""
        for col in LINK_COLUMNS:
            key = raw[col].iloc[i]
            key = "" if core._blank(key) else str(key).strip().upper()
            if key in learned:
                found = learned[key].most_common(1)[0][0]
                break
        out.append(found), how.append("linked" if found else "none")
    return out, how


def auto_aliases(*location_sets: set[str]) -> dict[str, str]:
    """Longer name that starts with a shorter name from the other side -> the shorter name."""
    a, b = location_sets
    aliases = {}
    for mine, other in ((a, b), (b, a)):
        for loc in mine - other:
            matches = [o for o in other if loc.startswith(o + " ")]
            if matches:
                aliases[loc] = max(matches, key=len)
    return aliases


def normalize_sap(raw: pd.DataFrame, config: RecoConfig, pk_map: dict[str, str] | None = None,
                  locations: list[str] | None = None, how: list[str] | None = None) -> pd.DataFrame:
    pk_map = pk_map or SAP_PK_MAP
    order = core.resolve_date_order(config, raw["Posting Date"])
    if locations is None:
        locations, how = sap_locations(raw)
    out = pd.DataFrame(index=raw.index)
    keys = [core._id_text(v) for v in raw["Posting Key"]]
    out["source_file"], out["source_row"] = raw["source_file"], raw["source_row"]
    out["raw_location"] = [clean_place(v) for v in locations]
    out["location_source"] = how
    out["raw_dc_flag"] = [f"PK{k}" if k else "" for k in keys]
    out["dc_flag"] = [pk_map.get(k, core.UNMAPPED) for k in keys]
    out["value_date"] = [core.parse_date(v, order) or core.INVALID_DATE for v in raw["Posting Date"]]
    out["location"] = [normalize_location(v, config.location_aliases) for v in out["raw_location"]]
    parsed = [core.parse_amount(v) for v in raw["Amount in Local Currency"]]
    out["amount_ok"] = [p is not None for p in parsed]
    out["amount"] = [0.0 if p is None else abs(p) for p in parsed]
    out["signed_amount"] = [0.0 if p is None else p for p in parsed]
    out["reference_no"] = raw["Document Number"].map(core._id_text)
    out["description"] = raw["G/L Acct Long Text"].map(lambda v: "" if core._blank(v) else str(v).strip())
    out["match_key"] = core._match_key(out)
    return out.reset_index(drop=True)


def _relabel(text: str) -> str:
    return text.replace("Bank", "SAP")


def run_sap_reco(sap_raw: pd.DataFrame, cms_raw: pd.DataFrame, config: RecoConfig | None = None,
                 file_issues: list[dict] | None = None, pk_map: dict[str, str] | None = None,
                 auto_alias: bool = True) -> RecoResult:
    config = config or RecoConfig(date_order="auto")
    cms_raw = cms_raw.copy()
    preferred = core.cms_location_values(cms_raw)  # the clean Location column when the file has one
    original_cms_location = preferred.copy()
    cms_raw["pickup_location"] = preferred.map(clean_place)
    if "Location" in cms_raw:
        cms_raw["Location"] = None
    locations, how = sap_locations(sap_raw)

    aliases = {}
    if auto_alias:
        manual = config.location_aliases
        sap_set = {normalize_location(v, manual) for v in map(clean_place, locations)}
        cms_set = {normalize_location(v, manual) for v in cms_raw["pickup_location"]}
        aliases = auto_aliases(sap_set, cms_set)
    final = RecoConfig(bank_dc_map=config.bank_dc_map, cms_dc_map=config.cms_dc_map,
                       location_aliases={**aliases, **config.location_aliases},
                       cms_amount_mode=config.cms_amount_mode, tolerance=config.tolerance,
                       date_order=config.date_order)
    sap = normalize_sap(sap_raw, final, pk_map, locations, how)
    cms = core.normalize_cms(cms_raw, final)
    cms["raw_location"] = original_cms_location.map(lambda v: "" if core._blank(v) else str(v).strip()).values

    summary = core.reconcile(sap, cms, final)
    summary = summary.rename(columns={c: _relabel(c) for c in summary.columns})
    summary["Status"] = summary["Status"].map(_relabel)
    diag, warnings = core.diagnostics(sap, cms, final, file_issues)
    for section, item in ((a, b) for a, b in aliases.items()):
        diag.loc[len(diag)] = ["Auto location aliases applied", section, f"-> {item}"]
    for src, label in (("linked", "location borrowed from a linked line"), ("none", "no location found -> CORPORATE")):
        n = int((sap["location_source"] == src).sum())
        if n:
            diag.loc[len(diag)] = ["SAP location source", src, f"{n} rows ({label})"]
    if (sap["location_source"] == "none").any():
        warnings.append(f"SAP: {int((sap['location_source'] == 'none').sum())} rows have no derivable location "
                        "(treated as CORPORATE)")
    if final.date_order == "auto":
        for label, col in (("SAP Posting Date", sap_raw["Posting Date"]), ("CMS value_date", cms_raw["value_date"])):
            text_dates = [v for v in col if isinstance(v, str) and core._NUMERIC_DATE.match(v)]
            if text_dates and core.detect_date_order(text_dates) is None:
                warnings.append(f"{label}: month/day order could not be detected (no day above 12); read as day-first. "
                                "Pass --date-order MDY if these are month-first.")
    diag["Section"] = diag["Section"].map(_relabel)
    diag["Detail"] = diag["Detail"].map(_relabel)
    warnings = [_relabel(w) for w in warnings]
    final_status = summary[summary["Status"] != core.MATCHED].reset_index(drop=True)
    result = RecoResult(summary, final_status, diag, sap, cms, warnings, final, bank_label="SAP",
                        period=core.period_summary(summary, "SAP", final.tolerance))
    return result


def period_counts(result: RecoResult) -> pd.DataFrame:
    p = result.period
    g = p.groupby("Status").agg(Groups=("Status", "size"), SAP=("SAP Total", "sum"), CMS=("CMS Total", "sum"),
                                Variance=("Variance", "sum"))
    g = g.reindex([core.MATCHED, core.MISMATCH, "SAP Only", core.CMS_ONLY]).fillna(0)
    g["Groups"] = g["Groups"].astype(int)
    return g.round(2)


def counts(result: RecoResult) -> pd.DataFrame:
    statuses = [core.MATCHED, core.MISMATCH, "SAP Only", core.CMS_ONLY]
    g = result.summary.groupby("Status").agg(Rows=("Status", "size"), SAP=("SAP Total", "sum"),
                                             CMS=("CMS Total", "sum"), Variance=("Variance", "sum"))
    g = g.reindex(statuses).fillna(0)
    g["Rows"] = g["Rows"].astype(int)
    return g.round(2)


def run_folders(sap_dir, cms_dir, config: RecoConfig | None = None, pk_map=None, auto_alias=True,
                sap_sheets: list[str] | None = None) -> RecoResult:
    """sap_sheets: only read these sheet names from the SAP workbooks (e.g. ["CMS DATA"]); default all sheets."""
    sap_raw, sap_issues = core.read_folder(sap_dir, lambda path: read_sap_file(path, sap_sheets))
    cms_raw, cms_issues = core.read_folder(cms_dir, core.read_cms_file)
    issues = [{**i, "file": f"[sap] {i['file']}"} for i in sap_issues] + \
             [{**i, "file": f"[cms] {i['file']}"} for i in cms_issues]
    return run_sap_reco(sap_raw, cms_raw, config, issues, pk_map, auto_alias)
