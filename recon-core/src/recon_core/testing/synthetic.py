"""Synthetic OBR / EMSIS files shaped like the real exports. No real ENIL data.

Each row is a dict of logical fields; `write_report` turns rows into a spreadsheet with the
real report's headers, so tests exercise the same reader and column maps as production.
"""

import random
from dataclasses import dataclass
from pathlib import Path

import xlsxwriter

from recon_core.sources.base import SourceSpec
from recon_core.sources.revenue import EMSIS, OBR

CHANNELS = {
    "5039": "DELHI MIRCHI 98.3",
    "5041": "MUMBAI MIRCHI 98.3",
    "5042": "KOLKATA MIRCHI 98.3",
    "5087": "DOHA MIRCHIONE 89.6",
    "5088": "BAHRAIN MIRCHI 104.2",
    "5090": "MIRCHI NEW JERSEY 92.7 FM",
}
GROUPS = ["Airtime", "Multimedia", "Amplification", "Marketing", "On Air Properties", "Activation"]
AGENCIES = ["Alpha Media Pvt Ltd", "Beta Ads LLP", "Gamma Communications", "Delta Brand Works"]


@dataclass
class Row:
    ro: int
    agr: int
    net: str  # as text, like the export ("6750", "11333.46")
    duration: str = "300"
    deal_group: str = "Airtime"
    gl_account: str = "55106000"
    channel_id: str = "5039"
    year_month: str = "202606"
    agency: str = "Alpha Media Pvt Ltd"
    rate_type: str = "Rate / 10 Sec"
    comm_type: str = "Airtime"
    deal_type: str = "Airtime"
    er_net: str = ""  # ER Net Amount
    source_channel: str | None = None  # sourcing station; defaults to the channel's name
    currency: str = "INR"
    profit_center: str = ""  # stage 2: e.g. "P290220300"
    internal_order: str = ""  # stage 2: Parent IO, e.g. "8710020163"

    def cells(self) -> dict[str, str]:
        return {
            "ro": f"{self.ro}.0" if self.ro else "0",  # exports carry floats
            "agr": str(self.agr),
            "net_paise": self.net,
            "duration_x100": self.duration,
            "year_month": self.year_month,
            "deal_group": self.deal_group,
            "gl_account": self.gl_account,
            "channel_id": self.channel_id,
            "channel_name": CHANNELS.get(self.channel_id, "OTHER STATION"),
            "agency": self.agency,
            "currency": self.currency,
            "source_channel": self.source_channel or CHANNELS.get(self.channel_id, "OTHER STATION"),
            "rate_type": self.rate_type,
            "comm_type": self.comm_type,
            "deal_type": self.deal_type,
            "er_net_paise": self.er_net,
            "profit_center": self.profit_center,
            "internal_order": self.internal_order,
        }


def write_report(path: str | Path, spec: SourceSpec, rows: list[Row], *, title_rows: int = 0,
                 extra_headers: tuple[str, ...] = ()) -> Path:
    """Write rows with the report's real headers. `title_rows` adds junk lines above the header."""
    path = Path(path)
    fields = [(name, f.header) for name, f in spec.fields.items()]
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("Report")
    for i in range(title_rows):
        ws.write(i, 0, f"Report title line {i + 1}")
    headers = [h for _, h in fields] + list(extra_headers)
    ws.write_row(title_rows, 0, headers)
    for r, row in enumerate(rows, start=title_rows + 1):
        cells = row.cells()
        ws.write_row(r, 0, [cells.get(name, "") for name, _ in fields])
    wb.close()
    return path


def random_pair(seed: int = 7, keys: int = 60) -> tuple[list[Row], list[Row]]:
    """Mostly matching OBR/EMSIS rows with a few realistic differences sprinkled in."""
    rng = random.Random(seed)
    obr: list[Row] = []
    emsis: list[Row] = []
    for i in range(keys):
        ro = 1000 + i
        agr = rng.choice([0, 0, 0, 40000 + i])
        group = rng.choice(GROUPS)
        channel = rng.choice(list(CHANNELS))
        agency = rng.choice(AGENCIES)
        lines = [rng.randint(500, 900_000) + rng.choice([0, 0.5, 0.46]) for _ in range(rng.randint(1, 4))]
        for amount in lines:
            obr.append(Row(ro, agr, f"{amount:.2f}", deal_group=group, channel_id=channel, agency=agency))
        total = sum(lines)
        twist = rng.random()
        if twist < 0.05:
            continue  # only in OBR
        if twist < 0.10:
            total += 0.37  # rounding
        elif twist < 0.13:
            total += 2500  # real difference
        # EMSIS often splits the same total into a different number of lines
        emsis.append(Row(ro, agr, f"{total:.2f}", duration=str(300 * len(lines)),
                         deal_group=group, channel_id=channel, agency=agency))
    emsis.append(Row(9999, 0, "1200.00"))  # only in EMSIS
    return obr, emsis


# ---------- SAP revenue dump (stage 2) ----------

# The real dump's 18 columns, in order. The amount column is named differently in some months.
SAP_COLUMNS = ("Account", "Year/Month", "Description", "G/L Acct Long Text", "BusA", "Type", "{amount}",
               "Document Header Text", "Text", "DocumentNo", "Cost Ctr", "Pstng Date", "User Name", "Order",
               "Profit Ctr", "CoCd", "Crcy", "Reference")


@dataclass
class SapLine:
    profit_center: str
    amount: str  # as exported: revenue is negative, e.g. "-6750.00"
    header_text: str = ""  # e.g. "EMSIS000006801202604" (RO 6801, FY 2026, period 04)
    order: str = ""
    doc_type: str = "D1"  # EMSIS system posting (D1, D2); any other type, e.g. "SS", is a manual entry
    period: str = "2026/04"
    document_no: str = "9000000001"
    account: str = "30010010"
    text: str = ""
    user_name: str = "BATCHUSER"
    posting_date: str = "2026-07-31"

    def cells(self) -> dict[str, str]:
        return {"Account": self.account, "Year/Month": self.period, "Description": "Revenue - Airtime",
                "G/L Acct Long Text": "Advertisement revenue", "BusA": "1000", "Type": self.doc_type,
                "{amount}": self.amount, "Document Header Text": self.header_text, "Text": self.text,
                "DocumentNo": self.document_no, "Cost Ctr": "", "Pstng Date": self.posting_date,
                "User Name": self.user_name, "Order": self.order, "Profit Ctr": self.profit_center,
                "CoCd": "1000", "Crcy": "INR", "Reference": ""}


def write_sap_dump(path: str | Path, lines: list[SapLine], *, amount_header: str = "Local Crcy Amt",
                   title_rows: int = 0) -> Path:
    """Write SAP revenue lines with the dump's headers (amount header as given, e.g. " Amt in loc.cur.")."""
    path = Path(path)
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("Sheet1")
    for i in range(title_rows):
        ws.write(i, 0, f"Line item display {i + 1}")
    ws.write_row(title_rows, 0, [c.replace("{amount}", amount_header) for c in SAP_COLUMNS])
    for r, line in enumerate(lines, start=title_rows + 1):
        cells = line.cells()
        ws.write_row(r, 0, [cells[c] for c in SAP_COLUMNS])
    wb.close()
    return path


def emsis_header(ro: int, period: str = "202604") -> str:
    """Document Header Text of a system posting for an RO: EMSIS + 9-digit RO + fiscal year + period."""
    return f"EMSIS{ro:09d}{period}"


def write_ptoc(path: str | Path, pairs: list[tuple[str, str]], descriptions: dict[str, str] | None = None, *,
               data_sheet: bool = True, pivot_sheet: bool = True) -> Path:
    """Write a PTOC report like SAP's export: a two-column pivot ("Sheet1", child -> parent, with a Grand Total
    row) and the raw "Data" sheet (Parent IO number, IO Description, ..., Child IO Number)."""
    path = Path(path)
    descriptions = descriptions or {}
    wb = xlsxwriter.Workbook(str(path))
    if pivot_sheet:
        ws = wb.add_worksheet("Sheet1")
        ws.write_row(0, 0, ["Child IO Number", "Parent IO number"])
        for r, (child, parent) in enumerate(sorted(pairs), start=1):
            ws.write_row(r, 0, [child, parent])
        ws.write(len(pairs) + 1, 0, "Grand Total")
    if data_sheet:
        ws = wb.add_worksheet("Data")
        ws.write_row(0, 0, ["Parent IO number", "Parent IO Created Da", "IO Description", "Budgeted Amount",
                            "Child IO Number", "Child IO Business Ar", "Child IO Business Ar", "Child IO Created Dat",
                            "Child IO actual Amou"])
        for r, (child, parent) in enumerate(pairs, start=1):
            ws.write_row(r, 0, [parent, "01.07.2026", descriptions.get(parent, ""), "0", child, "1003", "EVENTS",
                                "01.07.2026", "0.00"])
    wb.close()
    return path


TRACKER_COLUMNS = ("Sr. No.", "Region", "Month", "Agr ID", "Release Order", "Internal Order (IO)",
                   "Internal Order Description", "Brand Name", "Agency", "Client", "Profit Center (A Basis)", "A Basis",
                   "B Basis", "GL Code", "GL Description", "Document No", "Prebilling/Consumption", "Amount",
                   "Remark (if any)", "RO Category Name", "Deal type Name", "Comm Type Name", "Seconds", "Sales person",
                   "PERNR", "Agency No", "Adv Id", "Channel ID-Playing", "Sourcing Channel ID", "Commercial type ID")


@dataclass
class TrackerLine:
    document_no: str
    profit_center: str
    gl_code: str
    amount: str  # as typed by the team: the sign is not reliable
    entry_type: str = "Consumption"
    release_order: str = ""
    client: str = ""
    b_basis: str = ""
    ro_category: str = ""
    comm_type: str = ""


def write_tracker(path: str | Path, lines: list[TrackerLine], *, sheet: str = "DATA", decoy_sheet: bool = True,
                  repeat_header_at: int | None = None) -> Path:
    """A manual entry tracker in Finance's template. `decoy_sheet` adds a pivot sheet before the data (like the
    teams' files); `repeat_header_at` pastes the header again inside the data (like Manan's file)."""
    path = Path(path)
    wb = xlsxwriter.Workbook(str(path))
    if decoy_sheet:
        pivot = wb.add_worksheet("Sheet3")
        pivot.write_row(0, 0, ["Document No", "Internal Order (IO)", "GL Code", "Profit Center (A Basis)", "Total"])
    ws = wb.add_worksheet(sheet)
    ws.write_row(0, 0, list(TRACKER_COLUMNS))
    r = 1
    for i, line in enumerate(lines):
        if repeat_header_at is not None and i == repeat_header_at:
            ws.write_row(r, 0, list(TRACKER_COLUMNS))
            r += 1
        cells = {"Sr. No.": str(i + 1), "Month": "2026-07-01", "Release Order": line.release_order,
                 "Profit Center (A Basis)": line.profit_center, "B Basis": line.b_basis, "Client": line.client,
                 "GL Code": line.gl_code, "Document No": line.document_no, "Prebilling/Consumption": line.entry_type,
                 "Amount": line.amount, "RO Category Name": line.ro_category, "Comm Type Name": line.comm_type}
        ws.write_row(r, 0, [cells.get(c, "") for c in TRACKER_COLUMNS])
        r += 1
    wb.close()
    return path
