"""Revenue reco stage 1: OBR (bookings) vs EMSIS ZEMSIS119 (billing).

Steps: key each row as "RO&AgrID" -> apply Finance's value rules (Brand Placement, duration) ->
tag exclusions -> set aside rows with no key -> sum amount and duration per key on each side ->
compare -> prove the totals tie.
"""

from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from recon_core.rules import DEFAULT_REVENUE_RULES, Rule, tag_exclusions
from recon_core.sources.base import Problem, SourceData, load_source
from recon_core.sources.revenue import EMSIS, OBR
from recon_core.validate import check_pair, check_source

DEFAULT_TOLERANCE_PAISE = 1_000  # Rs 10

MATCHED = "Matched"
ROUNDING = "Rounding"
AMOUNT_DIFF = "Amount difference"
DURATION_DIFF = "Duration difference"
ONLY_OBR = "Only in OBR"
ONLY_EMSIS = "Only in EMSIS"
STATUSES = (MATCHED, ROUNDING, AMOUNT_DIFF, DURATION_DIFF, ONLY_OBR, ONLY_EMSIS)

SIDES = ("obr", "emsis")
BRAND_PLACEMENT = "brand placement"


@dataclass(frozen=True)
class Logic:
    """Finance's value rules, applied to every row before matching (both files).

    - Brand Placement: Comm / Commercial type Name or Deal type Name contains "Brand Placement" and Net
      Amount is 0 -> use ER Net Amount.
    - Duration: only rows priced per 10 seconds or per count carry seconds; CPM / CPV rows carry
      impressions and views, so their duration is not compared.
    """

    brand_placement: bool = True
    duration_rate_types: tuple[str, ...] | None = ("Rate / 10 Sec", "Rate / Count")
    brand_placement_fields: tuple[str, ...] = ("comm_type", "deal_type")  # where "Brand Placement" is looked for

    def to_json(self) -> dict:
        return {"version": 3, "brand_placement": self.brand_placement,
                "brand_placement_fields": list(self.brand_placement_fields),
                "duration_rate_types": list(self.duration_rate_types) if self.duration_rate_types else None}

    @classmethod
    def from_json(cls, data: dict | None) -> "Logic":
        if not data:  # runs made before these rules existed
            return LEGACY
        types = data.get("duration_rate_types")
        # Version 2 runs looked in Comm Type Name as well as Deal type Name.
        fields = data.get("brand_placement_fields") or ["comm_type", "deal_type"]
        return cls(bool(data.get("brand_placement")), tuple(types) if types else None, tuple(fields))


LEGACY = Logic(brand_placement=False, duration_rate_types=None)


class RunBlocked(ValueError):
    """The files have errors; `problems` explains them."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(p.message for p in problems if p.level == "error"))


@dataclass(frozen=True)
class Control:
    name: str
    expected: int
    actual: int

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


@dataclass
class Stage1Result:
    month: str
    tolerance_paise: int
    rules: tuple[Rule, ...]
    logic: Logic
    obr: SourceData
    emsis: SourceData
    rows: dict[str, pl.DataFrame]  # per side: normalised rows + key, excluded_rule, missing_id
    keys: pl.DataFrame
    controls: list[Control]
    problems: list[Problem] = field(default_factory=list)

    @property
    def controls_ok(self) -> bool:
        return all(c.ok for c in self.controls)

    def side_totals(self, side: str) -> dict:
        rows = self.rows[side]
        included = rows.filter(pl.col("excluded_rule").is_null() & ~pl.col("missing_id"))
        excluded = rows.filter(pl.col("excluded_rule").is_not_null())
        missing = rows.filter(pl.col("excluded_rule").is_null() & pl.col("missing_id"))
        by_rule = (
            excluded.group_by("excluded_rule")
            .agg(pl.len().alias("rows"), pl.col("net_paise").sum().alias("net_paise"))
            .sort("excluded_rule")
        )
        filled = rows.filter(pl.col("bp_filled"))
        not_counted = rows.filter(pl.col("duration_not_counted"))
        return {
            "as_exported": {"rows": rows.height, "net_paise": int(rows["net_file_paise"].sum()),
                            "duration_x100": int(rows["duration_file_x100"].sum())},
            "adjustments": {
                "brand_placement": {"rows": filled.height,
                                    "net_paise": int((filled["net_paise"] - filled["net_file_paise"]).sum())},
                "duration_not_counted": {"rows": not_counted.height,
                                         "duration_x100": int(not_counted["duration_file_x100"].sum())},
            },
            "file": _totals(rows),
            "included": _totals(included),
            "excluded": _totals(excluded),
            "missing_id": _totals(missing),
            "excluded_by_rule": {
                r["excluded_rule"]: {"rows": r["rows"], "net_paise": int(r["net_paise"])}
                for r in by_rule.iter_rows(named=True)
            },
        }

    def status_summary(self) -> dict[str, dict]:
        grouped = self.keys.group_by("status").agg(
            pl.len().alias("keys"),
            pl.col("obr_paise").sum().alias("obr_paise"),
            pl.col("emsis_paise").sum().alias("emsis_paise"),
            pl.col("gap_paise").sum().alias("gap_paise"),
        )
        found = {r["status"]: r for r in grouped.iter_rows(named=True)}
        return {
            s: {
                "keys": int(found[s]["keys"]) if s in found else 0,
                "obr_paise": int(found[s]["obr_paise"] or 0) if s in found else 0,
                "emsis_paise": int(found[s]["emsis_paise"] or 0) if s in found else 0,
                "gap_paise": int(found[s]["gap_paise"] or 0) if s in found else 0,
            }
            for s in STATUSES
        }


def _totals(frame: pl.DataFrame) -> dict:
    return {
        "rows": frame.height,
        "net_paise": int(frame["net_paise"].sum()),
        "duration_x100": int(frame["duration_x100"].sum()),
    }


def _prepare(data: SourceData, rules: tuple[Rule, ...], logic: Logic) -> pl.DataFrame:
    frame = data.frame.with_columns(
        (pl.col("ro").cast(pl.String) + "&" + pl.col("agr").cast(pl.String)).alias("key"),
        ((pl.col("ro") == 0) & (pl.col("agr") == 0)).alias("missing_id"),
        pl.col("net_paise").alias("net_file_paise"),
        pl.col("duration_x100").alias("duration_file_x100"),
    )
    if logic.brand_placement and "er_net_paise" not in data.absent:
        text = pl.concat_str([pl.col(f).fill_null("") for f in logic.brand_placement_fields], separator=" ").str.to_lowercase()
        filled = (text.str.contains(BRAND_PLACEMENT, literal=True) & (pl.col("net_paise") == 0)
                  & (pl.col("er_net_paise") != 0))
    else:
        filled = pl.lit(False)
    if logic.duration_rate_types is not None and "rate_type" not in data.absent:
        wanted = [t.strip().lower() for t in logic.duration_rate_types]
        not_counted = ~pl.col("rate_type").fill_null("").str.strip_chars().str.to_lowercase().is_in(wanted)
    else:
        not_counted = pl.lit(False)
    frame = frame.with_columns(filled.alias("bp_filled"), not_counted.alias("duration_not_counted"))
    frame = frame.with_columns(
        pl.when(pl.col("bp_filled")).then(pl.col("er_net_paise")).otherwise(pl.col("net_paise")).alias("net_paise"),
        pl.when(pl.col("duration_not_counted")).then(0).otherwise(pl.col("duration_x100")).alias("duration_x100"),
    )
    return tag_exclusions(frame, rules)


def _currency_check(rows: pl.DataFrame, rules: tuple[Rule, ...], label: str) -> list[Problem]:
    """International stations are billed in foreign currency; an INR row from one of them is worth a look."""
    station_rules = {r.name for r in rules if r.enabled and r.field == "source_channel"}
    if not station_rules:
        return []
    inr = rows.filter(pl.col("excluded_rule").is_in(list(station_rules))
                      & (pl.col("currency").fill_null("").str.strip_chars().str.to_uppercase() == "INR"))
    if not inr.height:
        return []
    return [Problem("warning", f"{label}: {inr.height} rows from the international stations are billed in INR "
                               f"(rows {', '.join(map(str, inr['excel_row'].head(5).to_list()))}); they are still "
                               "left out with the station, please check")]


def _logic_problems(data: SourceData, logic: Logic) -> list[Problem]:
    label = data.spec.label
    out = []
    if logic.brand_placement and "er_net_paise" in data.absent:
        out.append(Problem("warning", f"{label}: no ER Net Amount column, so Brand Placement rows with Net Amount 0 "
                                      "could not be filled"))
    if logic.duration_rate_types is not None and "rate_type" in data.absent:
        out.append(Problem("warning", f"{label}: no rate type column ({data.spec.fields['rate_type'].header}), so "
                                      "duration is compared on every row"))
    return out


def _per_key(rows: pl.DataFrame, side: str) -> pl.DataFrame:
    counted = rows.filter(pl.col("excluded_rule").is_null() & ~pl.col("missing_id"))
    return counted.group_by("key").agg(
        pl.col("ro").first(),
        pl.col("agr").first(),
        pl.len().alias(f"{side}_rows"),
        pl.col("net_paise").sum().alias(f"{side}_paise"),
        pl.col("duration_x100").sum().alias(f"{side}_duration_x100"),
    )


def _compare(obr_keys: pl.DataFrame, emsis_keys: pl.DataFrame, tolerance: int) -> pl.DataFrame:
    joined = obr_keys.join(emsis_keys, on="key", how="full", coalesce=True, suffix="_emsis")
    joined = joined.with_columns(
        pl.coalesce("ro", "ro_emsis").alias("ro"),
        pl.coalesce("agr", "agr_emsis").alias("agr"),
    ).drop("ro_emsis", "agr_emsis")

    has_obr = pl.col("obr_rows").is_not_null()
    has_emsis = pl.col("emsis_rows").is_not_null()
    gap = pl.col("obr_paise").fill_null(0) - pl.col("emsis_paise").fill_null(0)
    gap_dur = pl.col("obr_duration_x100").fill_null(0) - pl.col("emsis_duration_x100").fill_null(0)

    status = (
        pl.when(~has_emsis).then(pl.lit(ONLY_OBR))
        .when(~has_obr).then(pl.lit(ONLY_EMSIS))
        .when(gap.abs() > tolerance).then(pl.lit(AMOUNT_DIFF))
        .when(gap_dur != 0).then(pl.lit(DURATION_DIFF))
        .when(gap != 0).then(pl.lit(ROUNDING))
        .otherwise(pl.lit(MATCHED))
    )
    zero_value = (
        (pl.col("obr_paise").fill_null(0) == 0)
        & (pl.col("emsis_paise").fill_null(0) == 0)
        & (pl.col("obr_duration_x100").fill_null(0) == 0)
        & (pl.col("emsis_duration_x100").fill_null(0) == 0)
    )
    return (
        joined.with_columns(
            gap.alias("gap_paise"),
            gap_dur.alias("gap_duration_x100"),
            status.alias("status"),
            zero_value.alias("zero_value"),
        )
        .select(
            "key", "ro", "agr",
            "obr_rows", "obr_paise", "obr_duration_x100",
            "emsis_rows", "emsis_paise", "emsis_duration_x100",
            "gap_paise", "gap_duration_x100", "status", "zero_value",
        )
        .sort("ro", "agr")
    )


def _controls(rows: dict[str, pl.DataFrame], keys: pl.DataFrame) -> list[Control]:
    controls: list[Control] = []
    included = {}
    for side in SIDES:
        frame = rows[side]
        inc = frame.filter(pl.col("excluded_rule").is_null() & ~pl.col("missing_id"))
        exc = frame.filter(pl.col("excluded_rule").is_not_null())
        mis = frame.filter(pl.col("excluded_rule").is_null() & pl.col("missing_id"))
        included[side] = inc
        label = side.upper()
        filled = frame.filter(pl.col("bp_filled"))
        controls.append(Control(
            f"{label} amount as exported + Brand Placement fills = amount used",
            int(frame["net_file_paise"].sum() + (filled["net_paise"] - filled["net_file_paise"]).sum()),
            int(frame["net_paise"].sum()),
        ))
        controls.append(Control(
            f"{label} duration as exported - duration not counted (CPM / CPV) = duration used",
            int(frame["duration_file_x100"].sum() - frame.filter(pl.col("duration_not_counted"))["duration_file_x100"].sum()),
            int(frame["duration_x100"].sum()),
        ))
        for measure, word in (("net_paise", "amount"), ("duration_x100", "duration")):
            controls.append(
                Control(
                    f"{label} file {word} = counted + excluded + missing ID",
                    int(frame[measure].sum()),
                    int(inc[measure].sum() + exc[measure].sum() + mis[measure].sum()),
                )
            )
        controls.append(
            Control(f"{label} counted rows = rows across keys", inc.height,
                    int(keys[f"{side}_rows"].fill_null(0).sum()))
        )
        controls.append(
            Control(f"{label} counted amount = amount across keys", int(inc["net_paise"].sum()),
                    int(keys[f"{side}_paise"].fill_null(0).sum()))
        )
    controls.append(
        Control(
            "Total gap = sum of key gaps",
            int(included["obr"]["net_paise"].sum() - included["emsis"]["net_paise"].sum()),
            int(keys["gap_paise"].sum()),
        )
    )
    return controls


def reconcile(
    obr: SourceData,
    emsis: SourceData,
    rules: tuple[Rule, ...] | list[Rule] = DEFAULT_REVENUE_RULES,
    tolerance_paise: int = DEFAULT_TOLERANCE_PAISE,
    logic: Logic = Logic(),
) -> Stage1Result:
    """Run stage 1 on two loaded reports. Raises RunBlocked if the files have errors."""
    rules = tuple(rules)
    problems = obr.problems + emsis.problems + check_source(obr) + check_source(emsis)
    problems += check_pair(obr, emsis)
    if any(p.level == "error" for p in problems):
        raise RunBlocked(problems)
    problems += _logic_problems(obr, logic) + _logic_problems(emsis, logic)

    rows = {"obr": _prepare(obr, rules, logic), "emsis": _prepare(emsis, rules, logic)}
    for side, data in (("obr", obr), ("emsis", emsis)):
        problems += _currency_check(rows[side], rules, data.spec.label)
    keys = _compare(_per_key(rows["obr"], "obr"), _per_key(rows["emsis"], "emsis"), tolerance_paise)
    month = rows["obr"]["year_month"][0]
    return Stage1Result(
        month=month,
        tolerance_paise=tolerance_paise,
        rules=rules,
        logic=logic,
        obr=obr,
        emsis=emsis,
        rows=rows,
        keys=keys,
        controls=_controls(rows, keys),
        problems=problems,
    )


def reconcile_files(
    obr_path: str | Path,
    emsis_path: str | Path,
    rules: tuple[Rule, ...] | list[Rule] = DEFAULT_REVENUE_RULES,
    tolerance_paise: int = DEFAULT_TOLERANCE_PAISE,
    logic: Logic = Logic(),
) -> Stage1Result:
    return reconcile(load_source(obr_path, OBR), load_source(emsis_path, EMSIS), rules, tolerance_paise, logic)
