"""Checks that run before matching. Errors stop the run; warnings are shown."""

import pandera.errors
import pandera.polars as pa
import polars as pl

from recon_core.normalize import rupees
from recon_core.sources.base import Problem, SourceData


class NormalizedRevenue(pa.DataFrameModel):
    """Shape every normalised revenue report must have."""

    excel_row: int = pa.Field(ge=1)
    ro: int = pa.Field(ge=0)
    agr: int = pa.Field(ge=0)
    net_paise: int
    duration_x100: int
    year_month: str = pa.Field(str_matches=r"^\d{6}$")
    deal_group: str
    gl_account: str
    channel_id: str

    class Config:
        strict = False  # display-only columns may follow


def _months(frame: pl.DataFrame) -> dict[str, int]:
    counts = frame.group_by("year_month").len().sort("year_month")
    return dict(zip(counts["year_month"].to_list(), counts["len"].to_list()))


def check_source(data: SourceData) -> list[Problem]:
    """Problems for one report (in addition to unreadable-value problems from loading)."""
    problems: list[Problem] = []
    frame = data.frame
    label = data.spec.label

    try:
        NormalizedRevenue.validate(frame, lazy=True)
    except pandera.errors.SchemaErrors as exc:
        failures = exc.failure_cases
        columns = sorted({str(c) for c in failures["column"].to_list() if c is not None})
        problems.append(Problem("error", f"{label}: invalid values in {', '.join(columns) or 'file'}"))

    months = _months(frame)
    if len(months) > 1:
        detail = ", ".join(f"{m or 'blank'}: {n} rows" for m, n in months.items())
        problems.append(Problem("error", f"{label}: more than one month in the file ({detail})"))

    keyless = frame.filter((pl.col("ro") == 0) & (pl.col("agr") == 0))
    if keyless.height:
        amount = rupees(int(keyless["net_paise"].sum()))
        problems.append(
            Problem(
                "warning",
                f"{label}: {keyless.height} rows have no Release Order and no Agreement ID "
                f"(Rs {amount}); they are listed under Missing ID",
            )
        )
    return problems


def check_pair(obr: SourceData, emsis: SourceData) -> list[Problem]:
    """Cross-file checks: both reports must be for the same month."""
    obr_months, emsis_months = set(_months(obr.frame)), set(_months(emsis.frame))
    if len(obr_months) == 1 and len(emsis_months) == 1 and obr_months != emsis_months:
        return [
            Problem(
                "error",
                f"Month mismatch: {obr.spec.label} is {next(iter(obr_months))}, "
                f"{emsis.spec.label} is {next(iter(emsis_months))}",
            )
        ]
    return []


def file_summary(data: SourceData) -> dict:
    """Numbers shown to the user right after upload, to compare with the source system."""
    frame = data.frame
    months = _months(frame)
    return {
        "source": data.spec.code,
        "label": data.spec.label,
        "file_name": data.file_name,
        "sha256": data.sha256,
        "sheet": data.sheet,
        "rows": frame.height,
        "month": next(iter(months)) if len(months) == 1 else None,
        "net_paise": int(frame["net_paise"].sum()),
        "duration_x100": int(frame["duration_x100"].sum()),
    }
