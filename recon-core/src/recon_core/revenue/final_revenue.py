"""Revenue reco stage 3, part B: the month's final revenue file (Finance's "Book7").

The final file is the Final EMSIS (stage 1's main sheet, 68 columns) with four more columns, Pre-billing,
Spl Discount Amount, Other Adjustment and Revenue, set so that revenue per station equals SAP's (system
postings + manual entries). Checked against Finance's July 2026 file, it has three blocks:

1. Billing rows: every Final EMSIS row, Revenue = Net Amount, except where stage 2 found SAP booked the order
   differently:
   - an order billed in foreign currency: Revenue = SAP's amount (the gap goes to Other Adjustment, SAP - EMSIS)
   - Brand Placement rows SAP never booked as revenue (their Net Amount came from ER Net): Revenue 0
2. Manual rows: one per SAP manual entry line (Type not D1/D2): Revenue = SAP's amount (sign turned), in
   Pre-billing, or Other Adjustment for reclass entries. Details (RO, client, IO, ...) come from the paired
   tracker line; amount, sign, profit centre and GL always come from SAP.
3. Reversal rows: a station reclass in SAP (a manual entry that takes revenue off a station, e.g. the Orange FM
   reclass) is shown as copies of that station's billing rows with Revenue negated. Finance keeps some rows
   (July: the "ASI Revenue" deal) so the reversed total equals the reclass.

After Revenue come the columns Finance asked for on 26 Oct 2026 (Remarks ... Manual Entry Tracker): the reason a row
differs from its Net Amount (e.g. "Foreign currency difference (Document - 8030011924)", the SAP document of the
order), the SAP document, the Parent IO from stage 2's PTOC mapping, and "Jul'26 Manual Entry" on rows that come from
manual entries. Four classification columns are left blank until Finance gives their rule.

Blocks 1's adjustments and block 3 are proposals: each is listed with its reason and the maker accepts or
rejects it. A rejected reclass falls back to one manual row; a rejected true-up leaves the row as billed.
Every column the final file adds is a lookup in the masters (revenue.mis).
"""

from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import BinaryIO

import polars as pl
import xlsxwriter

from recon_core.normalize import rupees
from recon_core.revenue.final_emsis import (
    FINAL_EMSIS_COLUMNS,
    MONTHS,
    _typed,
    column_value,
    fiscal_year,
    main_sheet_name,
    quarter,
    rows_by_tab,
)
from recon_core.revenue.mis import MIS_COLUMNS, mis_values
from recon_core.revenue.stage1 import Control
from recon_core.revenue.stage2 import Masters, decode_pc
from recon_core.revenue.stage3 import MERGED_COLUMNS, MERGED_EXTRA, Stage3Result, merged_entries
from recon_core.sources.base import Problem

EXTRA_COLUMNS = ("Pre-billing ", "Spl Discount Amount", "Other Adjustment", "Revenue")  # as in Finance's file
BOOK7_COLUMNS = tuple(h for h, _ in FINAL_EMSIS_COLUMNS) + EXTRA_COLUMNS  # the 72 columns of Finance's July file
REMARK_COLUMNS = ("Remarks", "GC/Non GC", "SB/PT/Nu/Inter/Exter", "Classification New", "Central/State Govt",
                  "Document Number", "IO Mapping (Parent IO)", "Manual Entry Tracker")  # asked for on 26 Oct 2026
FINAL_COLUMNS = BOOK7_COLUMNS + REMARK_COLUMNS
BILLING, MANUAL, REVERSAL = "Billing", "Manual entry", "Reversal"

OTHER_ADJUSTMENT = "other_adjustment"
ZERO_ROWS = "zero_rows"
REVERSE_ROWS = "reverse_rows"
PROPOSAL_LABEL = {OTHER_ADJUSTMENT: "Revenue = SAP (foreign currency)", ZERO_ROWS: "Not booked in SAP: revenue 0",
                  REVERSE_ROWS: "Station reclass: reverse billing rows"}
MAX_SUBSET_ROWS = 20  # Brand Placement rows searched for a set equal to an order's gap


@dataclass(frozen=True)
class Proposal:
    id: str  # stable across rebuilds, e.g. "fx:RO 8242", "zero:RO 452", "reclass:S12345"
    kind: str
    station: str  # frequency code
    order_key: str
    document_no: str
    profit_center: str
    amount_paise: int  # effect on Revenue
    rows: tuple[int, ...]  # EMSIS export rows (billing rows) it changes or copies
    reason: str
    sap_lines: tuple[str, ...] = ()  # SAP manual line ids it stands for (reclass)


@dataclass
class FinalRow:
    block: str
    values: dict  # final column -> value (rupees as numbers, text, dates)
    revenue_paise: int
    station: str  # frequency code, "" when the profit centre is blank or invalid
    source: str  # e.g. "EMSIS row 1234", "SAP S5678 + T2:14"


@dataclass
class FinalRevenue:
    month: str
    start_serial: int
    rows: list[FinalRow]
    proposals: list[Proposal]
    decisions: dict[str, bool]  # proposal id -> accepted (missing = not decided yet, built as accepted)
    tieout: pl.DataFrame  # per station: final revenue vs SAP revenue
    controls: list[Control]
    problems: list[Problem] = field(default_factory=list)

    @property
    def controls_ok(self) -> bool:
        return all(c.ok for c in self.controls)

    def accepted(self, proposal: Proposal) -> bool:
        return self.decisions.get(proposal.id, True)

    def blocks(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in self.rows:
            b = out.setdefault(r.block, {"rows": 0, "revenue_paise": 0})
            b["rows"] += 1
            b["revenue_paise"] += r.revenue_paise
        return out

    def total_paise(self) -> int:
        return sum(r.revenue_paise for r in self.rows)


def month_tag(month: str) -> str:
    """"202607" -> "Jul'26", as Finance names a month's manual entries."""
    return f"{MONTHS[int(month[4:6]) - 1]}'{month[2:4]}"


def manual_entry_label(month: str) -> str:
    return f"{month_tag(month)} Manual Entry"


def order_documents(stage3: Stage3Result) -> dict[str, str]:
    """Order key -> the SAP system document(s) that booked it, e.g. "RO 8242" -> "8030011924"."""
    system = stage3.stage2.sap_lines.filter(~pl.col("manual") & (pl.col("document_no").fill_null("") != ""))
    docs = system.group_by("order_key").agg(pl.col("document_no").unique().sort())
    return {k: ", ".join(v) for k, v in docs.iter_rows()}


def _paise(value) -> int:
    return round(float(value) * 100) if value not in (None, "") else 0


def _subset(values: list[tuple[int, int]], target: int) -> tuple[int, ...] | None:
    """Rows (id, paise) whose amounts add up exactly to target: all, one, or a small combination."""
    if not values:
        return None
    if sum(v for _, v in values) == target:
        return tuple(i for i, _ in values)
    for i, v in values:
        if v == target:
            return (i,)
    if len(values) <= MAX_SUBSET_ROWS:
        for size in range(2, min(len(values), 6) + 1):
            for combo in combinations(values, size):
                if sum(v for _, v in combo) == target:
                    return tuple(i for i, _ in combo)
    return None


def propose(stage3: Stage3Result, tolerance_paise: int) -> tuple[list[Proposal], list[Problem]]:
    """Adjustments that make each station's revenue equal SAP's, worked out from stage 2 and stage 3."""
    s2 = stage3.stage2
    emsis = s2.emsis_rows
    problems: list[Problem] = []
    proposals: list[Proposal] = []

    # True-up: only inside stations stage 2 found different.
    # Foreign currency (Finance: "other than INR curr, number will be picked up from SAP"): every such order.
    # Zeroing: only inside stations stage 2 found different.
    freq = s2.items["frequency"]
    stations = set(freq.filter(pl.col("needs_decision"))["code"].to_list())
    documents = order_documents(stage3)
    orders = s2.items["order"].filter(pl.col("gap_paise") != 0)
    for o in orders.iter_rows(named=True):
        rows = emsis.filter(pl.col("order_key") == o["code"])
        if rows.height == 0:
            continue
        currencies = {(c or "").strip().upper() for c in rows["currency"].to_list()} - {""}
        gap = int(o["gap_paise"])  # EMSIS - SAP
        station = rows["frequency"][0]
        if currencies and currencies != {"INR"} and o["sap_rows"] is not None:
            largest = rows.sort(pl.col("net_paise").abs(), descending=True).row(0, named=True)
            doc = documents.get(o["code"], "")
            proposals.append(Proposal(
                id=f"fx:{o['code']}", kind=OTHER_ADJUSTMENT, station=largest["frequency"], order_key=o["code"],
                document_no=doc, profit_center=largest["profit_center"], amount_paise=-gap,
                rows=(largest["excel_row"],),
                reason=f"{o['code']} is billed in {', '.join(sorted(currencies - {'INR'}))}; SAP booked "
                       f"{rupees(int(o['sap_paise'] or 0))} (document {doc or 'not found'}) against EMSIS "
                       f"{rupees(int(o['emsis_paise'] or 0))}: the exchange-rate difference goes to Other Adjustment"))
        elif gap > tolerance_paise and set(rows["frequency"].to_list()) & stations:
            bp = rows.filter(pl.col("bp_filled"))
            picked = _subset([(r["excel_row"], r["net_paise"]) for r in bp.iter_rows(named=True)], gap)
            if picked:
                proposals.append(Proposal(
                    id=f"zero:{o['code']}", kind=ZERO_ROWS, station=station, order_key=o["code"], document_no="",
                    profit_center=rows["profit_center"][0], amount_paise=-gap, rows=picked,
                    reason=f"{o['code']}: {len(picked)} Brand Placement row(s) ({rupees(gap)}, Net Amount from ER Net) "
                           f"that SAP did not book as revenue (SAP {rupees(int(o['sap_paise'] or 0))}); "
                           "their revenue comes through manual entries instead"))

    # Station reclass: an SAP manual line with no tracker line that takes revenue off a station.
    reversed_rows: set[int] = set()
    unpaired = stage3.sap_lines.filter(pl.col("tracker_line").is_null() & (pl.col("amount_paise") > 0))
    for line in unpaired.sort("profit_center", "excel_row").iter_rows(named=True):
        pc = line["profit_center"]
        rows = emsis.filter((pl.col("profit_center") == pc) & ~pl.col("excel_row").is_in(list(reversed_rows)))
        if rows.height == 0:
            continue
        amount = int(line["amount_paise"])  # revenue taken off the station
        diff = int(rows["net_paise"].sum()) - amount  # what must stay on the station
        keep: tuple[int, ...] | None = None
        if abs(diff) <= tolerance_paise:
            keep = ()
        else:
            for r in rows.sort("excel_row").iter_rows(named=True):
                if abs(r["net_paise"] - diff) <= tolerance_paise:
                    keep = (r["excel_row"],)
                    break
            if keep is None:
                groups = rows.group_by("key").agg(pl.col("excel_row"), pl.col("net_paise").sum())
                for g in groups.sort("key").iter_rows(named=True):
                    if abs(g["net_paise"] - diff) <= tolerance_paise:
                        keep = tuple(g["excel_row"])
                        break
        if keep is None:
            problems.append(Problem("warning", f"SAP reclass {line['document_no']} on {pc} ({rupees(amount)}): no set of "
                                               "billing rows adds up to it, so it is shown as a manual row"))
            continue
        reverse = rows.filter(~pl.col("excel_row").is_in(list(keep)))
        reversed_rows |= set(reverse["excel_row"].to_list())
        kept_text = (f"; kept {len(keep)} row(s) worth {rupees(int(rows.filter(pl.col('excel_row').is_in(list(keep)))['net_paise'].sum()))}"
                     if keep else "")
        proposals.append(Proposal(
            id=f"reclass:{line['line_id']}", kind=REVERSE_ROWS, station=pc[:6], order_key="",
            document_no=line["document_no"], profit_center=pc, amount_paise=-int(reverse["net_paise"].sum()),
            rows=tuple(sorted(reverse["excel_row"].to_list())), sap_lines=(line["line_id"],),
            reason=f"SAP {line['document_no']} ({(line.get('text') or line.get('header_text') or '').strip()}) takes "
                   f"{rupees(amount)} off {pc}: reverse {reverse.height} billing rows{kept_text}"))
    return proposals, problems


def _manual_values(sap: dict, tracker: dict | None, masters: Masters) -> tuple[dict, str]:
    t = tracker or {}
    keywords = masters.other_adjustment_keywords
    entry_type = (t.get("entry_type") or "").lower()
    column = "Other Adjustment" if any(k in entry_type for k in keywords) else "Pre-billing "
    values = {
        "Release order": _typed(t.get("release_order")) or 0, "Agr Id": _typed(t.get("agr_id")) or 0,
        "Agency ID": _typed(t.get("agency_no")) or 0, "Agency Name": t.get("agency") or None,
        "Adv ID": _typed(t.get("adv_id")) or 0, "Adv Name": t.get("client") or None, "Deal type Name": t.get("deal_type") or None,
        "Commercial type ID": _typed(t.get("commercial_type_id")), "Comm Type Name": t.get("comm_type") or None,
        "Brand Name": t.get("brand") or None, "RO Category Name": t.get("ro_category") or None,
        "Sales person": t.get("sales_person") or None, "GL Account": _typed(sap.get("account")),
        "GL Description": t.get("gl_desc") or sap.get("gl_text") or None,
        "Internal Order": _typed(t.get("internal_order") or sap.get("order")),
        "Internal order Desc": t.get("io_desc") or None, "Source Channel ID": _typed(t.get("source_channel_id")) or 0,
        "Profit Center": sap.get("profit_center") or None, "Playing Channel ID": _typed(t.get("playing_channel_id")) or 0,
        "Seconds": _typed(t.get("seconds")) or 0,  # blanks are 0 in Finance's file
    }
    return values, column


def build_final_revenue(stage3: Stage3Result, emsis_path: str | Path, masters: Masters, start_serial: int,
                        decisions: dict[str, bool] | None = None,
                        tolerance_paise: int | None = None) -> FinalRevenue:
    s2 = stage3.stage2
    s1 = s2.stage1
    month = s1.month
    tol = stage3.tolerance_paise if tolerance_paise is None else tolerance_paise
    decisions = dict(decisions or {})
    proposals, problems = propose(stage3, tol)
    accepted = [p for p in proposals if decisions.get(p.id, True)]
    zeroed = {r for p in accepted if p.kind == ZERO_ROWS for r in p.rows}
    fx = {p.rows[0]: p.amount_paise for p in accepted if p.kind == OTHER_ADJUSTMENT}
    fx_docs = {p.rows[0]: p.document_no for p in accepted if p.kind == OTHER_ADJUSTMENT}
    documents = order_documents(stage3)
    label = manual_entry_label(month)
    # Parent IO and order of each billing row, from stage 2 (same export rows as the stage 1 main sheet).
    row_info = {r["excel_row"]: (r["io"], r["order_key"]) for r in
                s2.emsis_rows.select("excel_row", "io", "order_key").iter_rows(named=True)}
    reversals = [p for p in accepted if p.kind == REVERSE_ROWS]
    consumed = {s for p in reversals for s in p.sap_lines}

    tabs, _ = rows_by_tab(s1, emsis_path)
    main = tabs.get(main_sheet_name(month), [])
    by_row = {r["excel_row"]: r for r in main}
    unknown: dict[str, set] = {"stations": set(), "sales teams": set(), "RO categories": set()}

    def billing_values(r: dict, serial: int) -> dict:
        values = {h: column_value(src, r, month, serial) for h, src in FINAL_EMSIS_COLUMNS}
        # Finance's final file shows the advertiser's short name (EMSIS "Adv Name1", without the city).
        if (r.get("Adv Name1") or "").strip():
            values["Adv Name"] = r["Adv Name1"].strip()
        mis = mis_values(masters, r.get("Profit Center"), r.get("Sales Team Name"), r.get("RO Category Name"),
                         r.get("Adv ID"))
        values.update(mis)
        io, key = row_info.get(r["excel_row"], ("", ""))
        values["Document Number"] = _typed(documents.get(key))
        values["IO Mapping (Parent IO)"] = _typed(io)
        if mis["A-Basis"] is None and r.get("Profit Center"):
            unknown["stations"].add((r.get("Profit Center") or "")[:6])
        if mis["B-Basis"] is None and r.get("Sales Team Name"):
            unknown["sales teams"].add(r["Sales Team Name"])
        if mis["Final Category"] is None and r.get("RO Category Name"):
            unknown["RO categories"].add(r["RO Category Name"])
        return values

    rows: list[FinalRow] = []
    serial = start_serial
    for r in main:
        values = billing_values(r, serial)
        net = r["net_paise"]
        other = fx.get(r["excel_row"], 0)
        revenue = 0 if r["excel_row"] in zeroed else net + other
        if other:
            values["Other Adjustment"] = other / 100
            values["Remarks"] = f"Foreign currency difference (Document - {fx_docs[r['excel_row']] or 'not found'})"
        if r["excel_row"] in zeroed:
            values["Remarks"] = "Not booked in SAP: revenue 0 (Brand Placement)"
        values["Revenue"] = revenue / 100
        decoded = decode_pc(r.get("Profit Center"))
        rows.append(FinalRow(BILLING, values, revenue, decoded["frequency"] if decoded else "", f"EMSIS row {r['excel_row']}"))
        serial += 1

    tracker_by_id = {t["line_id"]: t for t in stage3.tracker_lines.to_dicts()}
    sap_manual = stage3.sap_lines.sort("document_no", "excel_row")
    common = {"FY": fiscal_year(month), "Year Month": int(month), "Month": datetime(int(month[:4]), int(month[4:6]), 1),
              "Quarter": quarter(month)}
    for line in sap_manual.iter_rows(named=True):
        if line["line_id"] in consumed:
            continue
        tracker = tracker_by_id.get(line["tracker_line"]) if line["tracker_line"] else None
        values, column = _manual_values(line, tracker, masters)
        revenue = -int(line["amount_paise"])
        values.update(mis_values(masters, line["profit_center"], None, values.get("RO Category Name"),
                                 str(values.get("Adv ID") or ""), (tracker or {}).get("b_basis")))
        values.update({"Sl.No.": serial, **common, column: revenue / 100, "Revenue": revenue / 100,
                       "Document Number": _typed(line["document_no"]), "IO Mapping (Parent IO)": _typed(line.get("io")),
                       "Manual Entry Tracker": label})
        decoded = decode_pc(line["profit_center"])
        source = f"SAP {line['document_no']} ({line['line_id']})" + (f" + {tracker['file_name']} row {tracker['excel_row']}"
                                                                      if tracker else "")
        rows.append(FinalRow(MANUAL, values, revenue, decoded["frequency"] if decoded else "", source))
        serial += 1

    for p in reversals:
        for excel_row in p.rows:
            r = by_row[excel_row]
            values = billing_values(r, serial)
            values["Seconds"] = 0  # as in Finance's file: a reversal carries no seconds
            values["Revenue"] = -r["net_paise"] / 100
            values.update({"Remarks": f"Station reclass reversal (Document - {p.document_no})",
                           "Document Number": _typed(p.document_no), "Manual Entry Tracker": label})
            rows.append(FinalRow(REVERSAL, values, -r["net_paise"], p.station, f"reverses EMSIS row {excel_row} ({p.document_no})"))
            serial += 1

    for what, codes in unknown.items():
        if codes:
            problems.append(Problem("warning", f"{len(codes)} {what} not in the masters (e.g. {', '.join(sorted(codes)[:5])}); "
                                               "their MIS columns are blank"))

    # Station tie-out: final revenue vs SAP (system postings + manual entries), per frequency.
    final_by_station: dict[str, int] = {}
    for r in rows:
        final_by_station[r.station] = final_by_station.get(r.station, 0) + r.revenue_paise
    sap = s2.sap_lines.group_by("frequency").agg(pl.col("sap_paise").sum().alias("sap_paise"))
    final = pl.DataFrame({"frequency": list(final_by_station), "final_paise": list(final_by_station.values())},
                         schema={"frequency": pl.String, "final_paise": pl.Int64})
    tieout = final.join(sap, on="frequency", how="full", coalesce=True).fill_null(0).with_columns(
        (pl.col("final_paise") - pl.col("sap_paise")).alias("diff_paise"),
        pl.col("frequency").replace_strict(masters.frequencies, default="").alias("name"),
    ).with_columns(
        pl.when(pl.col("diff_paise").abs() <= tol).then(pl.lit("Ties")).otherwise(pl.lit("Residual")).alias("status")
    ).select("frequency", "name", "final_paise", "sap_paise", "diff_paise", "status").sort(
        pl.col("diff_paise").abs(), "frequency", descending=[True, False])

    billing = [r for r in rows if r.block == BILLING]
    manual = [r for r in rows if r.block == MANUAL]
    reversal = [r for r in rows if r.block == REVERSAL]
    manual_lines = sap_manual.filter(~pl.col("line_id").is_in(list(consumed)))
    net_total = sum(r["net_paise"] for r in main)
    controls = [
        Control("Billing rows = Final EMSIS rows (stage 1 counted)", s2.emsis_rows.height, len(billing)),
        Control("Billing Net Amount = Final EMSIS Net Amount", int(s2.emsis_rows["net_paise"].sum()), net_total),
        Control("Billing revenue = Net Amount - zeroed rows + other adjustments",
                net_total - sum(by_row[x]["net_paise"] for x in zeroed if x in by_row) + sum(fx.values()),
                sum(r.revenue_paise for r in billing)),
        Control("Manual rows = SAP manual lines not reversed", manual_lines.height, len(manual)),
        Control("Manual revenue = SAP manual amount (sign turned)", -int(manual_lines["amount_paise"].sum()),
                sum(r.revenue_paise for r in manual)),
        Control("Reversal revenue = reversed billing rows (sign turned)",
                -sum(by_row[x]["net_paise"] for p in reversals for x in p.rows), sum(r.revenue_paise for r in reversal)),
        Control("Total revenue = sum of the blocks", sum(r.revenue_paise for r in rows),
                sum(r.revenue_paise for r in billing) + sum(r.revenue_paise for r in manual)
                + sum(r.revenue_paise for r in reversal)),
        Control("Total difference to SAP = sum of station differences",
                sum(r.revenue_paise for r in rows) - int(s2.sap_lines["sap_paise"].sum()), int(tieout["diff_paise"].sum())),
    ]
    return FinalRevenue(month=month, start_serial=start_serial, rows=rows, proposals=proposals, decisions=decisions,
                        tieout=tieout, controls=controls, problems=problems)


# ---------- workbook ----------

def final_sheet_name(month: str) -> str:
    return f"Final revenue {MONTHS[int(month[4:6]) - 1]} {month[:4]}"


def manual_entries_sheet_name(month: str) -> str:
    return f"Manual entries {month_tag(month)}"


def write_manual_entries_sheet(book: xlsxwriter.Workbook, stage3: Stage3Result, month: str) -> int:
    """Every tracker's lines merged into one sheet in Finance's template (Sr. No. ... Commercial type ID)."""
    head = book.add_format({"bold": True, "bg_color": "#F1F5F9", "border": 1})
    extra = book.add_format({"bold": True, "bg_color": "#FFFF00", "border": 1})
    money = book.add_format({"num_format": "#,##0.00"})
    day = book.add_format({"num_format": "dd-mmm-yy"})
    ws = book.add_worksheet(manual_entries_sheet_name(month))
    for c, h in enumerate(MERGED_COLUMNS):
        ws.write(0, c, h, extra if h in MERGED_EXTRA else head)
    ws.freeze_panes(1, 0)
    rows = merged_entries(stage3)
    for i, r in enumerate(rows, start=1):
        for c, h in enumerate(MERGED_COLUMNS):
            v = r.get(h)
            if h == "Amount":
                ws.write_number(i, c, v, money)
                continue
            v = v if h in MERGED_EXTRA or h == "Sr. No." else _typed(v)
            if v is None or v == "":
                continue
            if isinstance(v, datetime):
                ws.write_datetime(i, c, v, day)
            elif isinstance(v, int | float):
                ws.write_number(i, c, v)
            else:
                ws.write_string(i, c, str(v))
    ws.autofilter(0, 0, max(len(rows), 1), len(MERGED_COLUMNS) - 1)
    return len(rows)


def write_manual_entries(stage3: Stage3Result, target: str | Path | BinaryIO) -> dict:
    """The month's manual entries, every tracker merged, as a workbook of its own."""
    book = xlsxwriter.Workbook(target, {"in_memory": True})
    lines = write_manual_entries_sheet(book, stage3, stage3.stage2.month)
    book.close()
    return {"lines": lines, "files": len(stage3.trackers)}


def write_final_revenue(final: FinalRevenue, stage3: Stage3Result, target: str | Path | BinaryIO,
                        run_info: dict | None = None) -> dict:
    """Finance's final revenue file: the final revenue sheet, the merged manual entries, then Adjustments, Manual entry
    reco, Station tie-out and Notes."""
    book = xlsxwriter.Workbook(target, {"in_memory": True})
    head = book.add_format({"bold": True, "bg_color": "#F1F5F9", "border": 1})
    extra = book.add_format({"bold": True, "bg_color": "#FFFF00", "border": 1})
    money = book.add_format({"num_format": "#,##0.00"})
    day = book.add_format({"num_format": "dd-mm-yyyy"})
    bold = book.add_format({"bold": True})

    ws = book.add_worksheet(final_sheet_name(final.month))
    for c, h in enumerate(FINAL_COLUMNS):
        ws.write(0, c, h, extra if h in EXTRA_COLUMNS or h in MIS_COLUMNS or h in REMARK_COLUMNS else head)
    ws.freeze_panes(1, 0)
    for i, r in enumerate(final.rows, start=1):
        for c, h in enumerate(FINAL_COLUMNS):
            v = r.values.get(h)
            if v is None or v == "":
                continue
            if isinstance(v, datetime):
                ws.write_datetime(i, c, v, day)
            elif isinstance(v, int | float):
                ws.write_number(i, c, v, money if h in EXTRA_COLUMNS or h in ("Net Amount", "Gross Amount") else None)
            else:
                ws.write_string(i, c, str(v))
    ws.autofilter(0, 0, max(len(final.rows), 1), len(FINAL_COLUMNS) - 1)
    write_manual_entries_sheet(book, stage3, final.month)

    adj = book.add_worksheet("Adjustments")
    cols = ["Kind", "Decision", "Station", "Order", "Document", "Profit Ctr", "Revenue effect (Rs)", "Rows", "Reason"]
    adj.write_row(0, 0, cols, head)
    adj.set_column(0, 0, 34)
    adj.set_column(8, 8, 90)
    for i, p in enumerate(final.proposals, start=1):
        decision = {True: "Accepted", False: "Rejected"}.get(final.decisions.get(p.id), "Not decided (applied)")
        adj.write_row(i, 0, [PROPOSAL_LABEL[p.kind], decision, p.station, p.order_key, p.document_no, p.profit_center])
        adj.write_number(i, 6, p.amount_paise / 100, money)
        adj.write_number(i, 7, len(p.rows))
        adj.write_string(i, 8, p.reason)
    r0 = len(final.proposals) + 3
    adj.write(r0, 0, "Manual rows: source of each", bold)
    adj.write_row(r0 + 1, 0, ["Sl.No.", "Source", "Profit Ctr", "GL", "Revenue (Rs)"], head)
    for i, r in enumerate([r for r in final.rows if r.block == MANUAL], start=r0 + 2):
        adj.write_row(i, 0, [r.values.get("Sl.No."), r.source, r.values.get("Profit Center"), r.values.get("GL Account")])
        adj.write_number(i, 4, r.revenue_paise / 100, money)

    reco = book.add_worksheet("Manual entry reco")
    rc = ["Document No", "Profit Ctr", "Status", "SAP lines", "SAP amount", "Tracker lines", "Tracker amount (as typed)",
          "Difference (SAP - tracker, SAP sign)", "Files", "Tracker PCs", "SAP header text", "SAP text"]
    reco.write_row(0, 0, rc, head)
    reco.set_column(0, 1, 14)
    reco.set_column(8, 11, 40)
    for i, it in enumerate(stage3.items.iter_rows(named=True), start=1):
        reco.write_row(i, 0, [it["document_no"], it["profit_center"], it["status"], it["sap_lines"] or 0])
        reco.write_number(i, 4, (it["sap_paise"] or 0) / 100, money)
        reco.write_number(i, 5, it["tracker_lines"] or 0)
        reco.write_number(i, 6, (it["tracker_paise"] or 0) / 100, money)
        reco.write_number(i, 7, (it["gap_paise"] or 0) / 100, money)
        reco.write_row(i, 8, [", ".join(it["files"] or []), ", ".join(it["tracker_pcs"] or []), it["header_text"] or "",
                              it["text"] or ""])

    tie = book.add_worksheet("Station tie-out")
    tie.write_row(0, 0, ["Frequency", "Station", "Final revenue (Rs)", "SAP revenue (Rs)", "Difference (Rs)", "Status"], head)
    tie.set_column(1, 1, 28)
    for i, t in enumerate(final.tieout.iter_rows(named=True), start=1):
        tie.write_row(i, 0, [t["frequency"] or "(no profit centre)", t["name"]])
        for c, k in ((2, "final_paise"), (3, "sap_paise"), (4, "diff_paise")):
            tie.write_number(i, c, t[k] / 100, money)
        tie.write(i, 5, t["status"])

    notes = book.add_worksheet("Notes")
    notes.set_column(0, 0, 60)
    notes.set_column(1, 2, 22)
    notes.write(0, 0, f"Final revenue file, {final.month}: Final EMSIS + manual entries, tied to SAP per station", bold)
    r = 2
    for k, v in (run_info or {}).items():
        notes.write(r, 0, str(k), bold)
        notes.write(r, 1, str(v))
        r += 1
    r += 1
    notes.write_row(r, 0, ["Block", "Rows", "Revenue (Rs)"], head)
    for block, b in final.blocks().items():
        r += 1
        notes.write_row(r, 0, [block, b["rows"]])
        notes.write_number(r, 2, b["revenue_paise"] / 100, money)
    r += 1
    notes.write(r, 0, "Total", bold)
    notes.write_number(r, 2, final.total_paise() / 100, money)
    r += 2
    notes.write_row(r, 0, ["Control", "Expected", "Actual", "Result"], head)
    for c in final.controls + stage3.controls:
        r += 1
        notes.write(r, 0, c.name)
        notes.write_number(r, 1, c.expected / (1 if "rows" in c.name or "lines" in c.name else 100))
        notes.write_number(r, 2, c.actual / (1 if "rows" in c.name or "lines" in c.name else 100))
        notes.write(r, 3, "OK" if c.ok else "FAILED")
    book.close()
    return {"rows": len(final.rows), "blocks": final.blocks(), "total_paise": final.total_paise()}
