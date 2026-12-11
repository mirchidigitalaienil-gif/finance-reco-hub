"""Exclusion rules: small, readable conditions that Finance can edit.

Rules are checked in order and the first match wins, so every excluded row carries exactly
one reason. A rule matches when the row's field value satisfies the operator against any value.
"""

from dataclasses import dataclass

import polars as pl

OPERATORS = {
    "equals": "is one of (ignoring case)",
    "contains": "contains (ignoring case)",
}


@dataclass(frozen=True)
class Rule:
    name: str
    field: str
    operator: str
    values: tuple[str, ...]
    enabled: bool = True

    def __post_init__(self):
        if self.operator not in OPERATORS:
            raise ValueError(f"unknown operator {self.operator!r}")
        if not self.values:
            raise ValueError(f"rule {self.name!r} has no values")

    def expression(self) -> pl.Expr:
        column = pl.col(self.field).fill_null("").str.strip_chars().str.to_lowercase()
        wanted = [v.strip().lower() for v in self.values]
        if self.operator == "equals":
            return column.is_in(wanted)
        return pl.any_horizontal([column.str.contains(v, literal=True) for v in wanted])


# The international stations, by sourcing station name (the Source Channel ID is sometimes 0 in EMSIS,
# so the name is the reliable key). Their rows are billed in BHD, QAR or USD.
DOHA_BAHRAIN = ("DOHA MIRCHIONE 89.6", "BAHRAIN MIRCHI 104.2")
NEW_JERSEY = ("MIRCHI NEW JERSEY 92.7 FM",)

# Reproduces the exclusion tabs in Finance's June working file (Gaana, BHD_QAR, NJ, Excluded,
# GL not considered); In-House rows carry no amount and sit on Finance's Gaana tab.
DEFAULT_REVENUE_RULES: tuple[Rule, ...] = (
    Rule("Gaana", "deal_group", "equals", ("Gaana",)),
    Rule("In-House", "comm_type", "equals", ("In-House",)),
    Rule("Brand licensing", "deal_group", "equals", ("BRAND LICENSING",)),
    Rule("Deferred revenue", "gl_account", "equals", ("24000601",)),
    Rule("Doha & Bahrain", "source_channel", "equals", DOHA_BAHRAIN),
    Rule("New Jersey", "source_channel", "equals", NEW_JERSEY),
)


def tag_exclusions(frame: pl.DataFrame, rules: tuple[Rule, ...] | list[Rule]) -> pl.DataFrame:
    """Add `excluded_rule` (rule name, or null when the row counts)."""
    reason: pl.Expr = pl.lit(None, dtype=pl.String)
    for rule in reversed([r for r in rules if r.enabled]):
        reason = pl.when(rule.expression()).then(pl.lit(rule.name)).otherwise(reason)
    return frame.with_columns(reason.alias("excluded_rule"))
