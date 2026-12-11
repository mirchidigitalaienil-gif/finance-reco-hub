"""Generic source loading: map report headers to logical fields and normalise values."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from recon_core.io.xlsx_reader import EXCEL_ROW, RawTable, ReadProblem, read_table
from recon_core.normalize import ValueProblem, clean_text, id_text, to_hundredths, to_int_id, to_iso_date

MAX_EXAMPLES = 5

# How each kind of logical field is converted, and its Polars type.
KINDS: dict[str, tuple[Callable[[str | None], object], pl.DataType]] = {
    "int_id": (to_int_id, pl.Int64),
    "id_text": (id_text, pl.String),
    "hundredths": (to_hundredths, pl.Int64),
    "text": (clean_text, pl.String),
    "date": (to_iso_date, pl.String),
}


@dataclass(frozen=True)
class FieldSpec:
    header: str
    kind: str
    required: bool = True
    aliases: tuple[str, ...] = ()  # other names the same column has in some exports

    @property
    def names(self) -> tuple[str, ...]:
        return (self.header, *self.aliases)

    def column(self, columns) -> str | None:
        """The name this field's column has in a file, or None if the file lacks it."""
        return next((n for n in self.names if n in columns), None)


@dataclass(frozen=True)
class SourceSpec:
    code: str  # "obr", "emsis"
    label: str  # shown to users
    fields: dict[str, FieldSpec]

    @property
    def required_headers(self) -> list[str | tuple[str, ...]]:
        """For read_table: a header name, or a tuple of alternatives when the field has aliases."""
        return [f.names if f.aliases else f.header for f in self.fields.values() if f.required]


@dataclass(frozen=True)
class Problem:
    level: str  # "error" stops the run, "warning" is shown
    message: str


@dataclass
class SourceData:
    spec: SourceSpec
    file_name: str
    sha256: str
    sheet: str
    frame: pl.DataFrame  # normalised: excel_row + logical fields
    problems: list[Problem] = field(default_factory=list)
    absent: tuple[str, ...] = ()  # optional logical fields whose column is not in this file

    @property
    def ok(self) -> bool:
        return not any(p.level == "error" for p in self.problems)


def _convert(raw: pl.DataFrame, spec: SourceSpec) -> tuple[pl.DataFrame, list[Problem]]:
    problems: list[Problem] = []
    rows = raw.get_column(EXCEL_ROW).to_list()
    columns: dict[str, pl.Series] = {"excel_row": pl.Series("excel_row", rows, dtype=pl.Int64)}
    for name, fspec in spec.fields.items():
        convert, dtype = KINDS[fspec.kind]
        header = fspec.column(raw.columns)
        if header is None:
            columns[name] = pl.Series(name, [convert(None)] * raw.height, dtype=dtype)
            continue
        values, bad = [], []
        for row_no, cell in zip(rows, raw.get_column(header).to_list()):
            try:
                values.append(convert(cell))
            except ValueProblem:
                values.append(convert(None))
                bad.append(f"row {row_no}: {cell!r}")
        if bad:
            examples = "; ".join(bad[:MAX_EXAMPLES])
            more = f" (+{len(bad) - MAX_EXAMPLES} more)" if len(bad) > MAX_EXAMPLES else ""
            problems.append(
                Problem("error", f"'{header}' has {len(bad)} unreadable values: {examples}{more}")
            )
        columns[name] = pl.Series(name, values, dtype=dtype)
    return pl.DataFrame(columns), problems


def load_source(path: str | Path, spec: SourceSpec) -> SourceData:
    """Read and normalise one report. Unreadable files raise ReadProblem."""
    raw: RawTable = read_table(path, spec.required_headers)
    if raw.frame.height == 0:
        raise ReadProblem(f"{raw.file_name}: the sheet has headers but no data rows")
    frame, problems = _convert(raw.frame, spec)
    absent = tuple(name for name, f in spec.fields.items() if f.column(raw.frame.columns) is None)
    return SourceData(
        spec=spec,
        file_name=raw.file_name,
        sha256=raw.sha256,
        sheet=raw.sheet,
        frame=frame,
        problems=problems,
        absent=absent,
    )
