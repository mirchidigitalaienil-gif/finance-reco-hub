"""Revenue reco stage 3, part A: Finance's manual entry trackers vs SAP's manual entries.

Finance's rules (Adya, 22 Oct 2026):
- SAP: "Under Type exclude D1 & D2, rest are manual entries" (stage 2 already tags them).
- Trackers: "select only entries where GL code starts with 5" (the revenue leg of each journal entry).
- "Doct no & PC will get mapped with SAP entries (excl D1 & D2)".

Lines are paired one to one, most specific first:
  1. document + profit centre + GL + amount
  2. document + profit centre + amount
  3. document + amount, under another profit centre ("PC differs": the tracker's PC is wrong, SAP's is used)
  4. profit centre + GL + amount, under another document ("Document differs": in July the influencer accrual
     9920002192's 25 lines sit in Sudhir's tracker under 9920001950 / 9920002063)
Amounts are compared as absolute values, because the trackers' signs are not consistent (in July 37 lines
carry SAP's sign and 39 the opposite); a pair with the opposite sign is "sign reversed" and SAP's sign is used.
Each document + profit centre then gets one status. The output also keeps, for every SAP manual line, the
tracker line paired with it: the final revenue file takes its details (RO, client, IO, ...) from there.
"""

from dataclasses import dataclass, field

import polars as pl

from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE, Control
from recon_core.revenue.stage2 import Stage2Result
from recon_core.sources.base import Problem
from recon_core.sources.manual_tracker import TEMPLATE_COLUMNS, TrackerData

MATCHED = "Matched"
SIGN_REVERSED = "Sign reversed"
PC_DIFFERS = "PC differs"
DOC_DIFFERS = "Document differs"
AMOUNT_DIFF = "Amount difference"
ONLY_SAP = "Only in SAP"
ONLY_TRACKERS = "Only in trackers"
STATUSES = (AMOUNT_DIFF, DOC_DIFFERS, PC_DIFFERS, ONLY_SAP, ONLY_TRACKERS, SIGN_REVERSED, MATCHED)
NEEDS_DECISION = (AMOUNT_DIFF, DOC_DIFFERS, PC_DIFFERS, ONLY_SAP, ONLY_TRACKERS)

PAIR_LEVELS = {1: "document + PC + GL + amount", 2: "document + PC + amount", 3: "document + amount, other PC",
               4: "PC + GL + amount, other document"}


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


@dataclass
class Stage3Result:
    stage2: Stage2Result
    trackers: list[TrackerData]
    tolerance_paise: int
    sap_lines: pl.DataFrame  # SAP manual lines of the period + pairing (tracker line id, level, sign)
    tracker_lines: pl.DataFrame  # every tracker line (all files) + file, line id, pairing
    items: pl.DataFrame  # one row per document + profit centre
    controls: list[Control]
    problems: list[Problem] = field(default_factory=list)

    @property
    def controls_ok(self) -> bool:
        return all(c.ok for c in self.controls)

    def status_summary(self) -> dict[str, dict]:
        grouped = {r["status"]: r for r in self.items.group_by("status").agg(
            pl.len().alias("items"), pl.col("sap_paise").sum(), pl.col("tracker_paise").sum(),
            pl.col("needs_decision").sum()).iter_rows(named=True)}
        return {s: {"items": int(grouped[s]["items"]) if s in grouped else 0,
                    "sap_paise": int(grouped[s]["sap_paise"] or 0) if s in grouped else 0,
                    "tracker_paise": int(grouped[s]["tracker_paise"] or 0) if s in grouped else 0,
                    "needs_decision": int(grouped[s]["needs_decision"] or 0) if s in grouped else 0}
                for s in STATUSES}

    def totals(self) -> dict:
        revenue = self.tracker_lines.filter(pl.col("is_revenue"))
        return {
            "sap_manual": {"lines": self.sap_lines.height, "amount_paise": int(self.sap_lines["amount_paise"].sum()),
                           "paired": int(self.sap_lines["tracker_line"].is_not_null().sum())},
            "trackers": {"files": len(self.trackers), "lines": self.tracker_lines.height, "revenue_lines": revenue.height,
                         "revenue_paise": int(revenue["amount_paise"].sum()),
                         "paired": int(revenue["sap_line"].is_not_null().sum())},
            "files": [{"file_name": t.file_name, "sheet": t.sheet, **t.summary()} for t in self.trackers],
        }


def _tracker_frame(trackers: list[TrackerData]) -> pl.DataFrame:
    parts = []
    for i, t in enumerate(trackers):
        parts.append(t.lines.with_columns(
            pl.lit(i).alias("file_index"), pl.lit(t.file_name).alias("file_name"),
            (pl.lit(f"T{i + 1}:") + pl.col("excel_row").cast(pl.String)).alias("line_id")))
    if not parts:
        raise ValueError("no tracker files")
    return pl.concat(parts, how="vertical_relaxed")


def _pair(sap: list[dict], trk: list[dict]) -> list[tuple[str, str, int]]:
    """(SAP line id, tracker line id, level) pairs, most specific level first, one to one."""
    pairs: list[tuple[str, str, int]] = []
    sap_free = {s["line_id"]: s for s in sap}
    trk_free = {t["line_id"]: t for t in trk}
    keys = {
        1: lambda r: (r["document_no"], r["profit_center"], r["gl"], abs(r["amount_paise"])),
        2: lambda r: (r["document_no"], r["profit_center"], abs(r["amount_paise"])),
        3: lambda r: (r["document_no"], abs(r["amount_paise"])),
        4: lambda r: (r["profit_center"], r["gl"], abs(r["amount_paise"])),
    }
    for level, key in keys.items():
        waiting: dict[tuple, list[str]] = {}
        for line_id, t in trk_free.items():
            if t["document_no"] or level == 4:
                waiting.setdefault(key(t), []).append(line_id)
        for line_id, s in list(sap_free.items()):
            candidates = waiting.get(key(s))
            if candidates:
                tracker_id = candidates.pop(0)
                pairs.append((line_id, tracker_id, level))
                del sap_free[line_id]
                del trk_free[tracker_id]
    return pairs


def _duplicates(trk: pl.DataFrame) -> set[str]:
    """Tracker lines that appear in two or more files (same document, PC, GL and amount)."""
    groups = trk.group_by("document_no", "profit_center", "gl_code", "amount_paise").agg(
        pl.col("file_index").n_unique().alias("files"), pl.col("line_id"))
    return {lid for r in groups.filter(pl.col("files") > 1).iter_rows(named=True) for lid in r["line_id"]}


def reconcile_stage3(stage2: Stage2Result, trackers: list[TrackerData],
                     tolerance_paise: int = DEFAULT_TOLERANCE_PAISE) -> Stage3Result:
    problems: list[Problem] = [p for t in trackers for p in t.problems]
    all_trk = _tracker_frame(trackers)
    trk = all_trk.filter(pl.col("is_revenue"))
    sap = stage2.sap_lines.filter(pl.col("manual")).with_columns(
        (pl.lit("S") + pl.col("excel_row").cast(pl.String)).alias("line_id"),
        pl.col("document_no").fill_null(""), pl.col("profit_center").fill_null(""),
        pl.col("account").fill_null("").alias("gl"))

    sap_recs = sap.select("line_id", "document_no", "profit_center", "gl", "amount_paise").to_dicts()
    trk_recs = trk.select("line_id", "document_no", "profit_center", pl.col("gl_code").alias("gl"),
                          "amount_paise").to_dicts()
    pairs = _pair(sap_recs, trk_recs)
    pair_frame = pl.DataFrame(pairs, schema={"sap_line": pl.String, "tracker_line": pl.String, "pair_level": pl.Int64},
                              orient="row")
    trk_amount = dict(zip(trk["line_id"].to_list(), trk["amount_paise"].to_list()))
    sap = sap.join(pair_frame.rename({"sap_line": "line_id"}), on="line_id", how="left").with_columns(
        pl.col("tracker_line").map_elements(lambda t: trk_amount.get(t), return_dtype=pl.Int64).alias("tracker_amount"))
    sap = sap.with_columns(
        pl.when(pl.col("tracker_line").is_null()).then(pl.lit(None, dtype=pl.Boolean))
        .otherwise(pl.col("tracker_amount") != pl.col("amount_paise")).alias("sign_reversed"))
    all_trk = all_trk.join(pair_frame.rename({"tracker_line": "line_id"}), on="line_id", how="left")
    trk = all_trk.filter(pl.col("is_revenue"))

    trk = trk.with_columns(pl.col("document_no").alias("document_no_typed"))
    dups = _duplicates(trk)
    if dups:
        problems.append(Problem("warning", f"{_n(len(dups), 'tracker line')} appear in more than one file (same "
                                           "document, PC, GL and amount); check they are not counted twice"))

    # Items: document + PC, keyed by SAP's document and PC for paired lines.
    sap_pc = dict(zip(sap["line_id"].to_list(), sap["profit_center"].to_list()))
    sap_doc = dict(zip(sap["line_id"].to_list(), sap["document_no"].to_list()))
    trk = trk.with_columns(pl.coalesce(
        pl.col("sap_line").map_elements(lambda s: sap_pc.get(s), return_dtype=pl.String),
        pl.col("profit_center")).alias("item_pc"),
        pl.coalesce(pl.col("sap_line").map_elements(lambda s: sap_doc.get(s), return_dtype=pl.String),
                    pl.col("document_no")).alias("item_doc"),
        pl.col("line_id").is_in(list(dups)).alias("duplicate"))
    # A tracker amount aligned to SAP's sign where it is paired (its own sign is unreliable).
    trk = trk.with_columns(pl.when(pl.col("sap_line").is_not_null())
                           .then(-pl.col("amount_paise")).otherwise(pl.col("amount_paise")).alias("_neg"))
    sap_signed = dict(zip(sap["line_id"].to_list(), sap["amount_paise"].to_list()))
    trk = trk.with_columns(pl.struct("sap_line", "amount_paise").map_elements(
        lambda r: (abs(r["amount_paise"]) * (1 if sap_signed[r["sap_line"]] >= 0 else -1)) if r["sap_line"] else r["amount_paise"],
        return_dtype=pl.Int64).alias("aligned_paise")).drop("_neg")

    s_items = sap.group_by("document_no", "profit_center").agg(
        pl.len().alias("sap_lines"), pl.col("amount_paise").sum().alias("sap_paise"),
        pl.col("tracker_line").is_not_null().sum().alias("sap_paired"),
        (pl.col("pair_level") == 3).any().alias("pc_differs"),
        (pl.col("pair_level") == 4).any().alias("doc_differs"),
        pl.col("sign_reversed").fill_null(False).any().alias("any_reversed"),
        pl.col("header_text").drop_nulls().first().alias("header_text"),
        pl.col("text").drop_nulls().first().alias("text"),
        pl.col("doc_type").drop_nulls().first().alias("doc_type"))
    t_items = trk.drop("document_no").rename({"item_pc": "pc", "item_doc": "document_no"}).group_by("document_no", "pc").agg(
        pl.len().alias("tracker_lines"), pl.col("amount_paise").sum().alias("tracker_paise"),
        pl.col("aligned_paise").sum().alias("tracker_aligned_paise"),
        pl.col("sap_line").is_not_null().sum().alias("tracker_paired"),
        pl.col("file_name").unique().sort().alias("files"),
        pl.col("profit_center").unique().sort().alias("tracker_pcs"),
        pl.col("document_no_typed").unique().sort().alias("tracker_docs"),
        pl.col("duplicate").any().alias("duplicate")).rename({"pc": "profit_center"})
    items = s_items.join(t_items, on=["document_no", "profit_center"], how="full", coalesce=True)
    gap = pl.col("sap_paise").fill_null(0) - pl.col("tracker_aligned_paise").fill_null(0)
    complete = (pl.col("sap_paired") == pl.col("sap_lines")) & (pl.col("tracker_paired") == pl.col("tracker_lines"))
    status = (
        pl.when(pl.col("tracker_lines").is_null()).then(pl.lit(ONLY_SAP))
        .when(pl.col("sap_lines").is_null()).then(pl.lit(ONLY_TRACKERS))
        .when(complete & pl.col("doc_differs")).then(pl.lit(DOC_DIFFERS))
        .when(complete & pl.col("pc_differs")).then(pl.lit(PC_DIFFERS))
        .when(complete & pl.col("any_reversed")).then(pl.lit(SIGN_REVERSED))
        .when(complete).then(pl.lit(MATCHED))
        .otherwise(pl.lit(AMOUNT_DIFF))
    )
    items = items.with_columns(gap.alias("gap_paise"), status.alias("status")).with_columns(
        (pl.col("status").is_in(NEEDS_DECISION) & ((pl.col("gap_paise").abs() > tolerance_paise)
                                                  | pl.col("status").is_in([PC_DIFFERS, DOC_DIFFERS]))).alias("needs_decision"),
        pl.col("duplicate").fill_null(False),
        pl.col("files").fill_null([]), pl.col("tracker_pcs").fill_null([]), pl.col("tracker_docs").fill_null([]),
    ).with_columns(pl.col("document_no").fill_null(""), pl.col("profit_center").fill_null("")).select(
        "document_no", "profit_center", "status", "sap_lines", "sap_paise", "tracker_lines", "tracker_paise",
        "tracker_aligned_paise", "gap_paise", "needs_decision", "duplicate", "files", "tracker_pcs", "tracker_docs",
        "doc_type",
        "header_text", "text",
    ).sort(pl.col("gap_paise").abs(), "document_no", "profit_center", descending=[True, False, False])

    unpaired_sap = sap.filter(pl.col("tracker_line").is_null())
    if unpaired_sap.height:
        docs = sorted(set(unpaired_sap["document_no"].to_list()))
        problems.append(Problem("warning", f"{_n(unpaired_sap.height, 'SAP manual line')} ({_n(len(docs), 'document')}, "
                                           f"e.g. {', '.join(docs[:5])}) have no matching tracker line"))
    other_doc = sap.filter(pl.col("pair_level") == 4)
    if other_doc.height:
        problems.append(Problem("warning", f"{_n(other_doc.height, 'SAP manual line')} (documents "
                                           f"{', '.join(sorted(set(other_doc['document_no'].to_list()))[:5])}) are in the "
                                           "trackers under another document number; matched on PC, GL and amount"))
    moved = sap.filter(pl.col("pair_level") == 3)
    if moved.height:
        problems.append(Problem("warning", f"{_n(moved.height, 'tracker line')} carry a different profit centre from "
                                           f"SAP (documents {', '.join(sorted(set(moved['document_no'].to_list()))[:5])}); "
                                           "SAP's is used"))

    controls = [
        Control("SAP manual lines = paired + unpaired", sap.height,
                int(sap["tracker_line"].is_not_null().sum() + sap["tracker_line"].is_null().sum())),
        Control("SAP manual amount = sum of items", int(sap["amount_paise"].sum()), int(items["sap_paise"].fill_null(0).sum())),
        Control("SAP manual lines = lines across items", sap.height, int(items["sap_lines"].fill_null(0).sum())),
        Control("Tracker revenue amount = sum of items", int(trk["amount_paise"].sum()),
                int(items["tracker_paise"].fill_null(0).sum())),
        Control("Tracker revenue lines = lines across items", trk.height, int(items["tracker_lines"].fill_null(0).sum())),
        Control("Pairs: SAP side = tracker side", int(sap["tracker_line"].is_not_null().sum()),
                int(trk["sap_line"].is_not_null().sum())),
    ]
    for t in trackers:
        controls.append(Control(f"{t.file_name}: lines = revenue (GL 5) + other", t.lines.height,
                                t.revenue.height + (t.lines.height - t.revenue.height)))
    return Stage3Result(stage2=stage2, trackers=trackers, tolerance_paise=tolerance_paise, sap_lines=sap,
                        tracker_lines=all_trk.join(trk.select("line_id", "item_doc", "item_pc", "aligned_paise", "duplicate"),
                                                   on="line_id", how="left"),
                        items=items, controls=controls, problems=problems)


MERGED_EXTRA = ("File", "File row", "Revenue line (GL 5)", "Reco status")
MERGED_COLUMNS = tuple(h for h, _ in TEMPLATE_COLUMNS) + MERGED_EXTRA


def merged_entries(result: Stage3Result) -> list[dict]:
    """Every tracker line (both legs of each entry), merged in Finance's template: files in upload order, rows in
    file order, Sr. No. renumbered, amounts as typed; then which file and row it came from and its reco status."""
    status = {(i["document_no"], i["profit_center"]): i["status"] for i in result.items.iter_rows(named=True)}
    lines = result.tracker_lines.sort("file_index", "excel_row")
    out = []
    for n, line in enumerate(lines.iter_rows(named=True), start=1):
        row: dict = {"Sr. No.": n}
        for header, name in TEMPLATE_COLUMNS[1:]:
            row[header] = line[name] / 100 if name == "amount_paise" else (line.get(name) or None)
        row.update({"File": line["file_name"], "File row": line["excel_row"],
                    "Revenue line (GL 5)": "Yes" if line["is_revenue"] else "No",
                    "Reco status": status.get((line.get("item_doc"), line.get("item_pc")), "") if line["is_revenue"] else ""})
        out.append(row)
    return out
