"""Command line: python -m recon_core.revenue.cli OBR_FILE EMSIS_FILE --out reco.xlsx"""

import argparse
import sys

from recon_core.io.xlsx_reader import ReadProblem
from recon_core.normalize import rupees
from recon_core.revenue.excel import write_stage1_excel
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE, RunBlocked, reconcile_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Revenue reco stage 1: OBR vs EMSIS")
    parser.add_argument("obr")
    parser.add_argument("emsis")
    parser.add_argument("--out", help="write the Excel workbook here")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE_PAISE / 100,
                        help="rounding limit in rupees (default 10)")
    args = parser.parse_args(argv)

    try:
        result = reconcile_files(args.obr, args.emsis, tolerance_paise=round(args.tolerance * 100))
    except ReadProblem as exc:
        print(f"Cannot read file: {exc}", file=sys.stderr)
        return 2
    except RunBlocked as exc:
        for p in exc.problems:
            print(f"{p.level.upper()}: {p.message}", file=sys.stderr)
        return 2

    for p in result.problems:
        print(f"{p.level.upper()}: {p.message}")
    print(f"Month {result.month}")
    for side in ("obr", "emsis"):
        inc = result.side_totals(side)["included"]
        print(f"  {side.upper():5s} counted: {inc['rows']:6d} rows  Rs {rupees(inc['net_paise'])}")
    for status, s in result.status_summary().items():
        print(f"  {status:20s} {s['keys']:6d} keys  gap Rs {rupees(s['gap_paise'])}")
    print("Controls:", "all OK" if result.controls_ok else "FAILED")
    if args.out:
        write_stage1_excel(result, args.out)
        print(f"Wrote {args.out}")
    return 0 if result.controls_ok else 1


if __name__ == "__main__":
    sys.exit(main())
