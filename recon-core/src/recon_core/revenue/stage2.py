"""Revenue reco stage 2: Final EMSIS (billing) vs SAP revenue line items ("Rev Dump").

Finance validates the month's Final EMSIS against SAP on four parameters, both ways (EMSIS -> SAP and
SAP -> EMSIS): Frequency (station), Vertical, Parent IO and the document check. The first two come from
the profit centre, which both systems carry:

    P290220300: Frequency = first 6 characters ("P29022", mapped to a station name),
                Vertical  = the 6th and 7th digits after the "P" ("03" = MAE)

Parent IO: an order whose IO type (its first 4 digits) is a child type (by Finance's rule: ending in 50 or
111, e.g. 8650, 8750, 8111; plus 8012) rolls up to its Parent IO from the month's PTOC report; any other
order is its own Parent IO. The same is done to EMSIS's Internal Order. SAP revenue is a credit
(negative); it is turned positive so the difference reads EMSIS - SAP, the same as Finance's
"EMSIS Net Amount + SAP amount".

Document check: manual SAP postings (Type SS) are not part of any EMSIS bill. They are left out of the
other checks and listed on their own, grouped by document and profit centre (Finance's Doct_Check).
System postings carry the EMSIS order in the document header text, which gives an order-level view that
explains differences.

Runs made before this logic (no "logic" in their summary) used Location as a fourth parameter and a Parent
IO list kept in the masters; they are rebuilt that way (LEGACY).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from recon_core.io.xlsx_reader import read_table
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE, Control, Stage1Result
from recon_core.sources.base import Problem, SourceData

MATCHED = "Matched"
ROUNDING = "Rounding"
DIFFERENCE = "Difference"
ONLY_EMSIS = "Only in EMSIS"
ONLY_SAP = "Only in SAP"
STATUSES = (DIFFERENCE, ONLY_EMSIS, ONLY_SAP, ROUNDING, MATCHED)
NEEDS_DECISION = (DIFFERENCE, ONLY_EMSIS, ONLY_SAP)

PARAMS = ("frequency", "vertical", "io")  # compared and decided on; the document check is the manual entries list
LEGACY_PARAMS = ("location", "frequency", "vertical", "io")
PARAM_LABEL = {"location": "Location", "frequency": "Frequency", "vertical": "Vertical", "io": "Parent IO",
               "order": "Order (RO / Agreement)"}
NO_CODE = ""  # items whose profit centre (or order key) is blank or not readable
NO_CODE_NAME = {"location": "No / invalid profit centre", "frequency": "No / invalid profit centre",
                "vertical": "No / invalid profit centre", "io": "No IO", "order": "No order in header text"}

# Finance's verticals ("Category" in the working file), from the profit centre's 7th-8th characters.
DEFAULT_VERTICALS = {
    "01": "Radio", "02": "Radio", "03": "MAE", "04": "On Air Properties", "05": "Concerts", "06": "Multimedia",
    "07": "Tv Properties", "08": "Digital", "12": "Original Content", "13": "Marketing Tie-ups",
    "14": "Catalyst", "15": "Talent Management", "24": "Digital Platform", "25": "Digital Platform",
    "26": "Digital Platform",
}
DEFAULT_MANUAL_TYPES = ("SS",)  # runs made before Finance's rule (logic v2 and earlier)
# Finance's rule (Adya, 22 Oct 2026): "Under Type exclude D1 & D2, rest are manual entries".
DEFAULT_SYSTEM_TYPES = ("D1", "D2")
# Finance's rule: an order is a child IO (look its Parent IO up in PTOC) when its IO type, the first 4 digits,
# ends in 50 or 111, plus 8012 (PTOC and Finance's own file roll 8012 orders up to 8011 parents; confirmed by
# Finance on 23 Oct 2026).
DEFAULT_CHILD_IO_SUFFIXES = ("50", "111")
# In the final revenue file a manual entry goes to "Other Adjustment" when its tracker type is a reclass (July: the
# M-Ping reclass); every other manual entry goes to "Pre-billing".
DEFAULT_OTHER_ADJUSTMENT_KEYWORDS = ("re-class", "reclass")
STATION_ATTRS = ("sl_no", "classification", "top")  # A Sl.No., Classification, Top 8/27 Stations
DEFAULT_CHILD_IO_TYPES = ("8012",)

IO_CHILD_NOT_IN_PTOC = "Child IO not in PTOC"
IO_OTHER_PARENT = "In PTOC under another Parent IO"
IO_NOT_IN_MASTER = "Not in the Parent IO master"  # legacy runs

_PC = re.compile(r"^P\d{9}$")
_RO_HEADER = re.compile(r"^EMSIS(\d{9})(\d{4})(\d{2})$")  # EMSIS + RO + fiscal year + period (20 chars)
_AGR_HEADER = re.compile(r"^EMSIS(\d{9})(\d{2})$")  # EMSIS + Agreement ID + period (16 chars)
_MPING_HEADER = re.compile(r"^MPING\s*0*(\d+)$")  # MPING + RO
_PERIOD = re.compile(r"^(\d{4})\s*[/.-]\s*0*(\d{1,3})$")
_PERIOD_FIRST = re.compile(r"^0*(\d{1,3})\s*[/.-]\s*(\d{4})$")
_FREQ_SUFFIX = re.compile(r"\s*-\s*\d*\s*(\([^)]*\))?\s*$")  # "Bangalore -2 (95)", "Delhi - (98.3)" -> city


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def fiscal_period(yyyymm: str) -> str:
    """Calendar month -> SAP fiscal period (April-start year): "202607" -> "2026/04", "202701" -> "2026/10"."""
    year, month = int(yyyymm[:4]), int(yyyymm[4:6])
    return f"{year if month >= 4 else year - 1}/{(month - 4) % 12 + 1:02d}"


def normalise_period(text: str | None) -> str | None:
    """SAP Year/Month as "YYYY/PP"; accepts "2026/4", "2026.004", "004/2026". None if unreadable."""
    if not text:
        return None
    cleaned = str(text).strip()
    m = _PERIOD.match(cleaned)
    if m:
        return f"{m[1]}/{int(m[2]):02d}"
    m = _PERIOD_FIRST.match(cleaned)
    if m:
        return f"{m[2]}/{int(m[1]):02d}"
    return None


def decode_pc(pc: str | None) -> dict[str, str] | None:
    """Location / frequency / vertical codes of a profit centre, or None when it is blank or malformed."""
    text = (pc or "").strip().upper()
    if not _PC.match(text):
        return None
    return {"location": text[1:5], "frequency": text[0:6], "vertical": text[6:8]}


def order_key(header_text: str | None) -> tuple[str, str] | None:
    """(key, how) from SAP's Document Header Text: "RO 6801" or "Agr 40012"."""
    text = (header_text or "").strip().upper().replace(" ", "")
    if m := _RO_HEADER.match(text):
        return f"RO {int(m[1])}", "EMSIS RO"
    if m := _AGR_HEADER.match(text):
        return f"Agr {int(m[1])}", "EMSIS Agreement"
    if m := _MPING_HEADER.match(text):
        return f"RO {int(m[1])}", "MPING"
    return None


@dataclass(frozen=True)
class Masters:
    """Finance's lookups for stage 2. Versioned by the Hub; seeded from Finance's working file."""

    verticals: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_VERTICALS))
    frequencies: dict[str, str] = field(default_factory=dict)  # PC[0:6] -> station name, e.g. "Jaipur -1"
    locations: dict[str, str] = field(default_factory=dict)  # PC[1:5] -> city; derived from frequencies if absent
    io_parents: dict[str, str] = field(default_factory=dict)  # legacy runs only: SAP order -> Parent IO
    manual_types: tuple[str, ...] = DEFAULT_MANUAL_TYPES  # earlier runs: these SAP types were manual
    system_types: tuple[str, ...] = DEFAULT_SYSTEM_TYPES  # SAP types posted by EMSIS; any other type is manual
    child_io_suffixes: tuple[str, ...] = DEFAULT_CHILD_IO_SUFFIXES  # IO type ends in one of these -> child IO
    child_io_types: tuple[str, ...] = DEFAULT_CHILD_IO_TYPES  # or is one of these
    # MIS columns of the final revenue file (stage 3), seeded from a previous final file:
    station_attrs: dict[str, dict[str, str]] = field(default_factory=dict)  # station -> sl_no, classification, top
    sales_team_stations: dict[str, str] = field(default_factory=dict)  # Sales Team Name -> B-Basis station
    final_categories: dict[str, str] = field(default_factory=dict)  # RO Category Name -> Final Category
    final_category_overrides: dict[str, str] = field(default_factory=dict)  # "RO Category|Adv ID" -> Final Category
    other_adjustment_keywords: tuple[str, ...] = DEFAULT_OTHER_ADJUSTMENT_KEYWORDS  # tracker type -> Other Adjustment

    def to_json(self) -> dict:
        return {"version": 2, "verticals": dict(sorted(self.verticals.items())),
                "frequencies": dict(sorted(self.frequencies.items())),
                "locations": dict(sorted(self.locations.items())),
                "io_parents": dict(sorted(self.io_parents.items())), "manual_types": list(self.manual_types),
                "system_types": list(self.system_types),
                "station_attrs": {k: dict(v) for k, v in sorted(self.station_attrs.items())},
                "sales_team_stations": dict(sorted(self.sales_team_stations.items())),
                "final_categories": dict(sorted(self.final_categories.items())),
                "final_category_overrides": dict(sorted(self.final_category_overrides.items())),
                "other_adjustment_keywords": list(self.other_adjustment_keywords), "child_io_suffixes": list(self.child_io_suffixes), "child_io_types": list(self.child_io_types)}

    def is_child_io(self, order: str) -> bool:
        """A child IO by Finance's rule: its IO type (first 4 digits) ends in a child suffix or is a child type."""
        io_type = (order or "").strip()[:4]
        return len(io_type) == 4 and (io_type in self.child_io_types
                                      or any(io_type.endswith(s) for s in self.child_io_suffixes))

    @classmethod
    def from_json(cls, data: dict | None) -> "Masters":
        if not data:
            return cls()
        for name in ("verticals", "frequencies", "locations", "io_parents", "sales_team_stations", "final_categories",
                     "final_category_overrides"):
            value = data.get(name, {})
            if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
                raise ValueError(f"{name} must map text codes to text names")
        types = tuple(str(t).strip().upper() for t in data.get("manual_types", DEFAULT_MANUAL_TYPES) if str(t).strip())
        system = tuple(str(t).strip().upper() for t in data.get("system_types", DEFAULT_SYSTEM_TYPES) if str(t).strip())
        if not system:
            raise ValueError("at least one system document type (e.g. D1) is needed")
        attrs = data.get("station_attrs", {})
        if not isinstance(attrs, dict) or not all(isinstance(v, dict) for v in attrs.values()):
            raise ValueError("station_attrs must map station names to their attributes")
        keywords = tuple(str(t).strip().lower() for t in data.get("other_adjustment_keywords",
                                                                     DEFAULT_OTHER_ADJUSTMENT_KEYWORDS) if str(t).strip())
        suffixes = tuple(str(t).strip() for t in data.get("child_io_suffixes", DEFAULT_CHILD_IO_SUFFIXES) if str(t).strip())
        child_types = tuple(str(t).strip() for t in data.get("child_io_types", DEFAULT_CHILD_IO_TYPES) if str(t).strip())
        for value in (*suffixes, *child_types):
            if not value.isdigit() or len(value) > 4:
                raise ValueError(f"child IO types and endings are 1 to 4 digits, not {value!r}")
        return cls(
            verticals={k.strip(): v.strip() for k, v in data.get("verticals", DEFAULT_VERTICALS).items()},
            frequencies={k.strip().upper(): v.strip() for k, v in data.get("frequencies", {}).items()},
            locations={k.strip(): v.strip() for k, v in data.get("locations", {}).items()},
            io_parents={k.strip(): v.strip() for k, v in data.get("io_parents", {}).items()},
            manual_types=types,
            system_types=system,
            station_attrs={k.strip(): {a: str(b).strip() for a, b in v.items() if a in STATION_ATTRS}
                           for k, v in attrs.items()},
            sales_team_stations={k.strip(): v.strip() for k, v in data.get("sales_team_stations", {}).items()},
            final_categories={k.strip(): v.strip() for k, v in data.get("final_categories", {}).items()},
            final_category_overrides={k.strip(): v.strip() for k, v in data.get("final_category_overrides", {}).items()},
            other_adjustment_keywords=keywords,
            child_io_suffixes=suffixes,
            child_io_types=child_types,
        )

    def location_names(self) -> dict[str, str]:
        """City per location code: the master's, else the stations' names without "-1" / "-2"."""
        names: dict[str, set[str]] = {}
        for freq, name in self.frequencies.items():
            if len(freq) == 6:
                names.setdefault(freq[1:5], set()).add(_FREQ_SUFFIX.sub("", name).strip())
        derived = {code: " / ".join(sorted(n for n in found if n)) for code, found in names.items()}
        return {**derived, **self.locations}


def masters_from_working_file(path: str | Path, base: Masters | None = None) -> tuple[Masters, dict]:
    """Read station names and verticals from Finance's working file (sheet "Rev Dump_Final": Profit Ctr,
    Freq Name, Vertical, Category). Parent IOs are not taken from it: they come from each month's PTOC.
    Returns the masters and a report of what was found."""
    raw = read_table(path, ["Profit Ctr", "Freq Name", "Vertical", "Category"]).frame
    base = base or Masters()
    frequencies: dict[str, str] = {}
    verticals: dict[str, str] = {}
    conflicts = {"frequencies": 0, "verticals": 0}

    def put(target, kind, code, name):
        if not code or not name or name.startswith("#"):  # skip blanks and #N/A
            return
        if code in target and target[code] != name:
            conflicts[kind] += 1
            return
        target.setdefault(code, name)

    for r in raw.iter_rows(named=True):
        decoded = decode_pc(r.get("Profit Ctr"))
        if decoded:
            put(frequencies, "frequencies", decoded["frequency"], (r.get("Freq Name") or "").strip())
            put(verticals, "verticals", _vertical_code(r.get("Vertical")) or decoded["vertical"],
                (r.get("Category") or "").strip())
    masters = Masters(verticals={**base.verticals, **verticals}, frequencies=frequencies or dict(base.frequencies),
                      locations=dict(base.locations), io_parents=dict(base.io_parents),
                      manual_types=base.manual_types, system_types=base.system_types,
                      station_attrs=dict(base.station_attrs), sales_team_stations=dict(base.sales_team_stations),
                      final_categories=dict(base.final_categories),
                      final_category_overrides=dict(base.final_category_overrides),
                      other_adjustment_keywords=base.other_adjustment_keywords,
                      child_io_suffixes=base.child_io_suffixes,
                      child_io_types=base.child_io_types)
    report = {"rows": raw.height, "frequencies": len(frequencies), "verticals": len(verticals),
              "conflicts": conflicts}
    return masters, report


def _id(value) -> str:
    text = (str(value) if value is not None else "").strip()
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".")[0]
    return text


def _vertical_code(value) -> str:
    text = _id(value)
    return text.zfill(2) if text.isdigit() else text


# ---------- logic and Parent IOs ----------

@dataclass(frozen=True)
class Stage2Logic:
    """How a run compares. Stored with each run so it is rebuilt exactly as it was made."""

    params: tuple[str, ...] = PARAMS
    io_source: str = "ptoc"  # "ptoc": child-IO rule + the month's PTOC, both sides; "masters": legacy list, SAP only
    manual_rule: str = "not_system"  # "not_system": any Type but D1/D2 (Finance's rule); "types": the listed types (SS)

    def to_json(self) -> dict:
        return {"version": 3, "params": list(self.params), "io_source": self.io_source, "manual_rule": self.manual_rule}

    @classmethod
    def from_json(cls, data: dict | None) -> "Stage2Logic":
        if not data:  # runs made before PTOC and before Location was dropped
            return LEGACY
        # Version 2 runs (PTOC, before Finance's D1/D2 rule) treated the listed types (SS) as manual.
        return cls(tuple(data.get("params") or PARAMS), data.get("io_source") or "ptoc",
                   data.get("manual_rule") or "types")

    def manual_text(self, masters: "Masters") -> str:
        if self.manual_rule == "not_system":
            return f"any Type except {', '.join(masters.system_types)}"
        return f"Type {', '.join(masters.manual_types)}"


LEGACY = Stage2Logic(params=LEGACY_PARAMS, io_source="masters", manual_rule="types")


@dataclass(frozen=True)
class IoMap:
    """Turns an order (SAP Order or EMSIS Internal Order) into its Parent IO."""

    masters: Masters
    ptoc_parents: dict[str, str] | None  # the month's PTOC (child -> parent); None = legacy masters list
    descriptions: dict[str, str] = field(default_factory=dict)  # Parent IO -> description (PTOC)

    @classmethod
    def for_run(cls, masters: Masters, logic: Stage2Logic, ptoc=None) -> "IoMap":
        if logic.io_source == "masters":
            return cls(masters, None)
        return cls(masters, dict(ptoc.parents) if ptoc else {}, dict(ptoc.descriptions) if ptoc else {})

    def parent(self, order: str) -> tuple[str, str]:
        """(Parent IO, flag). The flag is "" or why the order needs a look."""
        order = (order or "").strip()
        if not order:
            return "", ""
        if self.ptoc_parents is None:  # legacy
            parents = self.masters.io_parents
            return parents.get(order, order), ("" if order in parents else IO_NOT_IN_MASTER)
        listed = self.ptoc_parents.get(order)
        if self.masters.is_child_io(order):
            return (listed, "") if listed else (order, IO_CHILD_NOT_IN_PTOC)
        if listed and listed != order:
            return order, IO_OTHER_PARENT
        return order, ""

    def column(self, orders: list[str]) -> tuple[pl.Series, pl.Series]:
        resolved = [self.parent(o) for o in orders]
        return (pl.Series("io", [r[0] for r in resolved], dtype=pl.String),
                pl.Series("io_flag", [r[1] for r in resolved], dtype=pl.String))


# ---------- result ----------

@dataclass
class Stage2Result:
    month: str  # YYYYMM
    period: str  # SAP fiscal period, e.g. "2026/04"
    tolerance_paise: int
    masters: Masters
    logic: Stage2Logic
    io_map: IoMap
    stage1: Stage1Result
    sap: SourceData
    sap_lines: pl.DataFrame  # this period's SAP lines, tagged (system and manual)
    emsis_rows: pl.DataFrame  # stage 1's counted EMSIS rows, tagged
    items: dict[str, pl.DataFrame]  # per parameter and "order": the comparison
    manual: pl.DataFrame  # manual entries grouped by document + profit centre
    other_periods: dict[str, dict]  # period -> {lines, amount_paise}
    controls: list[Control]
    problems: list[Problem] = field(default_factory=list)

    @property
    def controls_ok(self) -> bool:
        return all(c.ok for c in self.controls)

    def totals(self) -> dict:
        system = self.sap_lines.filter(~pl.col("manual"))
        manual = self.sap_lines.filter(pl.col("manual"))
        emsis = int(self.emsis_rows["net_paise"].sum())
        sap_system = int(system["sap_paise"].sum())
        sap_manual = int(manual["sap_paise"].sum())
        return {
            "emsis": {"rows": self.emsis_rows.height, "net_paise": emsis},
            "sap_file": {"lines": self.sap.frame.height, "amount_paise": int(self.sap.frame["amount_paise"].sum())},
            "sap_period": {"lines": self.sap_lines.height, "amount_paise": int(self.sap_lines["amount_paise"].sum()),
                           "revenue_paise": sap_system + sap_manual},
            "sap_system": {"lines": system.height, "revenue_paise": sap_system},
            "sap_manual": {"lines": manual.height, "revenue_paise": sap_manual,
                           "amount_paise": int(manual["amount_paise"].sum()), "entries": self.manual.height},
            "difference_paise": emsis - sap_system,  # EMSIS - SAP system postings
            "invalid_pc": {"sap_lines": int(self.sap_lines.filter(~pl.col("pc_ok")).height),
                           "emsis_rows": int(self.emsis_rows.filter(~pl.col("pc_ok")).height)},
        }

    def status_summary(self) -> dict[str, dict[str, dict]]:
        out: dict[str, dict[str, dict]] = {}
        for param, frame in self.items.items():
            grouped = {r["status"]: r for r in frame.group_by("status").agg(
                pl.len().alias("items"), pl.col("gap_paise").sum().alias("gap_paise"),
                pl.col("needs_decision").sum().alias("needs_decision")).iter_rows(named=True)}
            out[param] = {s: {"items": int(grouped[s]["items"]) if s in grouped else 0,
                              "gap_paise": int(grouped[s]["gap_paise"] or 0) if s in grouped else 0,
                              "needs_decision": int(grouped[s]["needs_decision"] or 0) if s in grouped else 0}
                          for s in STATUSES}
        return out


# ---------- tagging ----------

def _tag_pc(frame: pl.DataFrame, masters: Masters) -> pl.DataFrame:
    pc = pl.col("profit_center").fill_null("").str.strip_chars().str.to_uppercase()
    ok = pc.str.contains(r"^P\d{9}$")
    return frame.with_columns(
        pc.alias("profit_center"),
        ok.alias("pc_ok"),
        pl.when(ok).then(pc.str.slice(1, 4)).otherwise(pl.lit(NO_CODE)).alias("location"),
        pl.when(ok).then(pc.str.slice(0, 6)).otherwise(pl.lit(NO_CODE)).alias("frequency"),
        pl.when(ok).then(pc.str.slice(6, 2)).otherwise(pl.lit(NO_CODE)).alias("vertical"),
    )


def manual_expr(masters: Masters, logic: Stage2Logic) -> pl.Expr:
    """True for a manual SAP line: Finance's rule is any Type but D1/D2; earlier runs used the listed types."""
    doc_type = pl.col("doc_type").fill_null("").str.strip_chars().str.to_uppercase()
    if logic.manual_rule == "not_system":
        return ~doc_type.is_in([t.upper() for t in masters.system_types])
    return doc_type.is_in([t.upper() for t in masters.manual_types])


def _sap_lines(sap: SourceData, period: str, masters: Masters, io_map: IoMap,
               logic: Stage2Logic) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(this period's tagged lines, every line with its normalised period)."""
    frame = sap.frame.with_columns(
        pl.col("period").map_elements(normalise_period, return_dtype=pl.String).alias("period_norm"),
    )
    lines = frame.filter(pl.col("period_norm") == period)
    keys = [order_key(t) for t in lines["header_text"].to_list()]
    order = pl.col("order").fill_null("").str.strip_chars()
    io, io_flag = io_map.column(lines["order"].fill_null("").str.strip_chars().to_list())
    lines = _tag_pc(lines, masters).with_columns(
        manual_expr(masters, logic).alias("manual"),
        (-pl.col("amount_paise")).alias("sap_paise"),  # revenue is a credit: turn it positive
        order.alias("order"),
        io,
        io_flag,
        (io_flag != "").alias("io_not_in_master"),
        order.str.slice(0, 4).alias("aa"),
        pl.Series("order_key", [k[0] if k else NO_CODE for k in keys], dtype=pl.String),
        pl.Series("order_key_from", [k[1] if k else "" for k in keys], dtype=pl.String),
    )
    return lines, frame


def _emsis_rows(stage1: Stage1Result, masters: Masters, io_map: IoMap) -> pl.DataFrame:
    rows = stage1.rows["emsis"].filter(pl.col("excluded_rule").is_null() & ~pl.col("missing_id"))
    io = pl.col("internal_order").fill_null("").str.strip_chars()
    if io_map.ptoc_parents is None:  # legacy: EMSIS's Internal Order as it is
        known_ios = set(masters.io_parents.values()) | set(masters.io_parents)
        return _tag_pc(rows, masters).with_columns(
            io.alias("io"),
            pl.when((io != "") & ~io.is_in(list(known_ios))).then(pl.lit(IO_NOT_IN_MASTER)).otherwise(pl.lit(""))
            .alias("io_flag") if known_ios else pl.lit("").alias("io_flag"),
        ).with_columns((pl.col("io_flag") != "").alias("io_not_in_master"))
    parents, flags = io_map.column(rows["internal_order"].fill_null("").str.strip_chars().to_list())
    return _tag_pc(rows, masters).with_columns(parents, flags).with_columns(
        (pl.col("io_flag") != "").alias("io_not_in_master"))


def _emsis_order_keys(emsis: pl.DataFrame, sap_keys: set[str]) -> pl.Series:
    """Which SAP order key each EMSIS row belongs to: its RO if SAP posted against that RO, else its
    Agreement ID if SAP posted against that, else the RO (or the Agreement ID when there is no RO)."""
    out = []
    for ro, agr in zip(emsis["ro"].to_list(), emsis["agr"].to_list()):
        ro_key, agr_key = f"RO {ro}", f"Agr {agr}"
        if ro and ro_key in sap_keys:
            out.append(ro_key)
        elif agr and agr_key in sap_keys:
            out.append(agr_key)
        else:
            out.append(ro_key if ro else agr_key)
    return pl.Series("order_key", out, dtype=pl.String)


# ---------- comparison ----------

def _names(param: str, masters: Masters, io_map: IoMap) -> dict[str, str]:
    if param == "location":
        return masters.location_names()
    if param == "frequency":
        return dict(masters.frequencies)
    if param == "vertical":
        return dict(masters.verticals)
    if param == "io":
        return dict(io_map.descriptions)
    return {}


def compare(emsis: pl.DataFrame, sap: pl.DataFrame, column: str, tolerance: int, names: dict[str, str],
            known: set[str] | None, param: str) -> pl.DataFrame:
    """Full outer join of EMSIS and SAP totals per code. `known` = codes the masters list (None: no check)."""
    e = emsis.group_by(column).agg(pl.len().alias("emsis_rows"), pl.col("net_paise").sum().alias("emsis_paise"))
    s = sap.group_by(column).agg(pl.len().alias("sap_rows"), pl.col("sap_paise").sum().alias("sap_paise"))
    joined = e.join(s, on=column, how="full", coalesce=True).rename({column: "code"})
    gap = pl.col("emsis_paise").fill_null(0) - pl.col("sap_paise").fill_null(0)
    status = (
        pl.when(pl.col("sap_rows").is_null()).then(pl.lit(ONLY_EMSIS))
        .when(pl.col("emsis_rows").is_null()).then(pl.lit(ONLY_SAP))
        .when(gap.abs() > tolerance).then(pl.lit(DIFFERENCE))
        .when(gap != 0).then(pl.lit(ROUNDING))
        .otherwise(pl.lit(MATCHED))
    )
    codes = joined["code"].to_list()
    unmapped = [c == NO_CODE or (known is not None and c not in known) for c in codes]
    labels = [NO_CODE_NAME[param] if c == NO_CODE else names.get(c, "") for c in codes]
    out = joined.with_columns(
        gap.alias("gap_paise"),
        status.alias("status"),
        pl.Series("name", labels, dtype=pl.String),
        pl.Series("unmapped", unmapped, dtype=pl.Boolean),
    ).with_columns(
        (pl.col("status").is_in(NEEDS_DECISION) & (pl.col("gap_paise").abs() > tolerance)).alias("needs_decision"),
        pl.lit(param).alias("param"),
    )
    return out.select("param", "code", "name", "emsis_rows", "emsis_paise", "sap_rows", "sap_paise", "gap_paise",
                      "status", "unmapped", "needs_decision").sort(pl.col("gap_paise").abs(), "code", descending=[True, False])


def _io_flags(items: pl.DataFrame, sap: pl.DataFrame, emsis: pl.DataFrame) -> pl.DataFrame:
    """An IO is flagged when an order behind it (SAP or EMSIS) is a child IO missing from PTOC, or is listed in
    PTOC under another Parent IO (legacy: missing from the Parent IO master)."""
    flagged = set(sap.filter(pl.col("io_not_in_master"))["io"].to_list()) | set(
        emsis.filter(pl.col("io_not_in_master"))["io"].to_list())
    return items.with_columns((pl.col("unmapped") | pl.col("code").is_in(list(flagged))).alias("unmapped"))


def _manual_entries(manual: pl.DataFrame) -> pl.DataFrame:
    if manual.height == 0:
        return pl.DataFrame(schema={"document_no": pl.String, "profit_center": pl.String, "lines": pl.UInt32,
                                    "amount_paise": pl.Int64, "revenue_paise": pl.Int64, "header_text": pl.String,
                                    "text": pl.String, "user_name": pl.String, "posting_date": pl.String,
                                    "location": pl.String, "frequency": pl.String, "vertical": pl.String,
                                    "excel_rows": pl.List(pl.Int64)})
    return (
        manual.group_by("document_no", "profit_center")
        .agg(
            pl.len().alias("lines"),
            pl.col("amount_paise").sum(),
            pl.col("sap_paise").sum().alias("revenue_paise"),
            pl.col("header_text").first(), pl.col("text").first(), pl.col("user_name").first(),
            pl.col("posting_date").min(), pl.col("location").first(), pl.col("frequency").first(),
            pl.col("vertical").first(), pl.col("excel_row").sort().alias("excel_rows"),
        )
        .sort(pl.col("amount_paise").abs(), "document_no", descending=[True, False])
    )


def _controls(result_parts: dict) -> list[Control]:
    sap_all: pl.DataFrame = result_parts["sap_all"]
    lines: pl.DataFrame = result_parts["lines"]
    system: pl.DataFrame = result_parts["system"]
    manual: pl.DataFrame = result_parts["manual"]
    emsis: pl.DataFrame = result_parts["emsis"]
    items: dict[str, pl.DataFrame] = result_parts["items"]
    stage1: Stage1Result = result_parts["stage1"]
    other = sap_all.filter((pl.col("period_norm") != result_parts["period"]) | pl.col("period_norm").is_null())

    c = [
        Control("SAP file lines = this period + other periods", sap_all.height, lines.height + other.height),
        Control("SAP file amount = this period + other periods", int(sap_all["amount_paise"].sum()),
                int(lines["amount_paise"].sum() + other["amount_paise"].sum())),
        Control("SAP this period = system postings + manual entries (amount)", int(lines["amount_paise"].sum()),
                int(-(system["sap_paise"].sum() + manual["sap_paise"].sum()))),
        Control("SAP manual lines = lines across manual entries", manual.height,
                int(result_parts["manual_entries"]["lines"].sum()) if result_parts["manual_entries"].height else 0),
        Control("EMSIS amount = stage 1 EMSIS counted amount", int(stage1.side_totals("emsis")["included"]["net_paise"]),
                int(emsis["net_paise"].sum())),
    ]
    e_total, s_total = int(emsis["net_paise"].sum()), int(system["sap_paise"].sum())
    for param, frame in items.items():
        label = PARAM_LABEL[param]
        if param == "io":
            e_side = emsis.filter(pl.col("io") != "")
            s_side = system.filter(pl.col("io") != "")
            c.append(Control("IO: SAP system amount = with an IO + without", s_total,
                             int(s_side["sap_paise"].sum() + system.filter(pl.col("io") == "")["sap_paise"].sum())))
        else:
            e_side, s_side = emsis, system
        c.append(Control(f"{label}: EMSIS amount = sum of items", int(e_side["net_paise"].sum()),
                         int(frame["emsis_paise"].fill_null(0).sum())))
        c.append(Control(f"{label}: SAP amount = sum of items", int(s_side["sap_paise"].sum()),
                         int(frame["sap_paise"].fill_null(0).sum())))
        c.append(Control(f"{label}: EMSIS rows + SAP lines = rows across items", e_side.height + s_side.height,
                         int(frame["emsis_rows"].fill_null(0).sum() + frame["sap_rows"].fill_null(0).sum())))
        c.append(Control(f"{label}: difference = sum of item differences",
                         int(e_side["net_paise"].sum() - s_side["sap_paise"].sum()), int(frame["gap_paise"].sum())))
    c.append(Control("Total difference = EMSIS - SAP system postings", e_total - s_total,
                     int(items["frequency"]["gap_paise"].sum())))
    return c


def reconcile_stage2(stage1: Stage1Result, sap: SourceData, masters: Masters = Masters(),
                     tolerance_paise: int = DEFAULT_TOLERANCE_PAISE, ptoc=None,
                     logic: Stage2Logic = Stage2Logic()) -> Stage2Result:
    """Compare stage 1's counted EMSIS rows with the SAP dump's lines for the same fiscal period.
    `ptoc` is the month's PTOC report (recon_core.revenue.ptoc.Ptoc)."""
    problems: list[Problem] = list(sap.problems)
    io_map = IoMap.for_run(masters, logic, ptoc)
    if logic.io_source == "ptoc":
        if ptoc is None:
            problems.append(Problem("warning", "No PTOC report: child IOs cannot be rolled up to their Parent IO, so "
                                               "every order is compared as its own IO"))
        else:
            problems += list(ptoc.problems)
    period = fiscal_period(stage1.month)
    lines, sap_all = _sap_lines(sap, period, masters, io_map, logic)
    if lines.height == 0:
        found = sorted({p for p in sap_all["period_norm"].to_list() if p})
        problems.append(Problem("error", f"The SAP dump has no lines for {period} (the month {stage1.month}); "
                                         f"it holds {', '.join(found) or 'no readable periods'}"))
    unreadable = sap_all.filter(pl.col("period_norm").is_null())
    if unreadable.height:
        problems.append(Problem("warning", f"SAP dump: {_n(unreadable.height, 'line')} with an unreadable Year/Month "
                                           f"(rows {', '.join(map(str, unreadable['excel_row'].head(5).to_list()))}); "
                                           "they are counted under other periods"))
    emsis = _emsis_rows(stage1, masters, io_map)
    for absent in ("profit_center", "internal_order"):
        if absent in stage1.emsis.absent:
            header = stage1.emsis.spec.fields[absent].header
            problems.append(Problem("error" if absent == "profit_center" else "warning",
                                    f"EMSIS file has no '{header}' column, needed for stage 2"))
    system = lines.filter(~pl.col("manual"))
    manual = lines.filter(pl.col("manual"))

    tol = tolerance_paise
    known = {
        "location": set(masters.location_names()) if masters.frequencies or masters.locations else None,
        "frequency": set(masters.frequencies) if masters.frequencies else None,
        "vertical": set(masters.verticals),
    }
    items = {}
    for param in logic.params:
        if param == "io":
            items["io"] = _io_flags(compare(emsis.filter(pl.col("io") != ""), system.filter(pl.col("io") != ""), "io",
                                            tol, _names("io", masters, io_map), None, "io"), system, emsis)
        else:
            items[param] = compare(emsis, system, param, tol, _names(param, masters, io_map), known[param], param)
    sap_keys = set(system["order_key"].to_list()) - {NO_CODE}
    emsis = emsis.with_columns(_emsis_order_keys(emsis, sap_keys))
    items["order"] = compare(emsis, system, "order_key", tol, {}, None, "order").with_columns(
        pl.lit(False).alias("needs_decision"))  # a helper view: decisions are made on the four parameters

    for param, label in (("frequency", "Frequency"), ("vertical", "Vertical"), ("location", "Location")):
        if param not in items:
            continue
        unmapped = items[param].filter(pl.col("unmapped") & (pl.col("code") != NO_CODE))
        if unmapped.height:
            problems.append(Problem("warning", f"{label}: {_n(unmapped.height, 'code')} not in the masters "
                                               f"({', '.join(unmapped['code'].head(5).to_list())}); import or update the masters"))
    bad_pc = lines.filter(~pl.col("pc_ok"))
    if bad_pc.height:
        problems.append(Problem("warning", f"SAP dump: {_n(bad_pc.height, 'line')} of {period} with a blank or invalid "
                                           f"profit centre (rows {', '.join(map(str, bad_pc['excel_row'].head(5).to_list()))}); "
                                           "they are listed under 'No / invalid profit centre'"))
    if "io" in items:
        problems += _io_problems(system, emsis)

    manual_entries = _manual_entries(manual)
    other = sap_all.filter((pl.col("period_norm") != period) | pl.col("period_norm").is_null())
    other_periods = {
        (r["period_norm"] or "unreadable"): {"lines": int(r["lines"]), "amount_paise": int(r["amount_paise"])}
        for r in other.group_by("period_norm").agg(pl.len().alias("lines"), pl.col("amount_paise").sum())
        .sort("period_norm").iter_rows(named=True)
    }
    controls = _controls({"sap_all": sap_all, "lines": lines, "system": system, "manual": manual, "emsis": emsis,
                          "items": {p: items[p] for p in logic.params}, "stage1": stage1, "period": period,
                          "manual_entries": manual_entries})
    return Stage2Result(month=stage1.month, period=period, tolerance_paise=tolerance_paise, masters=masters,
                        logic=logic, io_map=io_map, stage1=stage1, sap=sap, sap_lines=lines, emsis_rows=emsis, items=items,
                        manual=manual_entries, other_periods=other_periods, controls=controls, problems=problems)


def _io_problems(system: pl.DataFrame, emsis: pl.DataFrame) -> list[Problem]:
    out = []
    for flag, what in ((IO_CHILD_NOT_IN_PTOC, "are child IOs missing from this month's PTOC; each is compared as its own IO"),
                       (IO_OTHER_PARENT, "are not child IO types but PTOC lists them under another Parent IO; check "
                                         "whether the child IO types need updating"),
                       (IO_NOT_IN_MASTER, "are not in the Parent IO master; each is compared as its own IO")):
        for label, frame, column in (("SAP order", system, "order"), ("EMSIS Internal Order", emsis, "internal_order")):
            flagged = sorted(set(frame.filter(pl.col("io_flag") == flag)[column].to_list()))
            if flagged:
                out.append(Problem("warning", f"IO: {_n(len(flagged), label)} ({', '.join(flagged[:5])}) {what}"))
    return out


class Stage2Blocked(ValueError):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(p.message for p in problems if p.level == "error"))


def check_blocking(result: Stage2Result) -> None:
    errors = [p for p in result.problems if p.level == "error"]
    if errors:
        raise Stage2Blocked(result.problems)


def sap_file_summary(data: SourceData) -> dict:
    """Shown right after upload: rows, the fiscal periods in the dump and the total amount."""
    frame = data.frame.with_columns(
        pl.col("period").map_elements(normalise_period, return_dtype=pl.String).alias("period_norm"))
    periods = {
        (r["period_norm"] or "unreadable"): {"lines": int(r["lines"]), "amount_paise": int(r["amount_paise"])}
        for r in frame.group_by("period_norm").agg(pl.len().alias("lines"), pl.col("amount_paise").sum())
        .sort("period_norm").iter_rows(named=True)
    }
    return {"source": data.spec.code, "label": data.spec.label, "file_name": data.file_name, "sha256": data.sha256,
            "sheet": data.sheet, "rows": frame.height, "month": None, "net_paise": int(frame["amount_paise"].sum()),
            "duration_x100": 0, "periods": periods}
