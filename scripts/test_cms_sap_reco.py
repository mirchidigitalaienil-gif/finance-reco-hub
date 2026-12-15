"""Dry-run the CMS folder vs SAP GL extract reconciliation on two folders.

    python scripts/test_cms_sap_reco.py --cms-dir <path> --sap-dir <path> --out <output.xlsx>
        [--aliases aliases.json]   # {"VIJAYWADA": "VIJAYAWADA", "KOLKATA": "CALCUTTA"} (either side)
        [--date-order auto|DMY|MDY] [--cms-amount-mode entry_amount|entry_amount_deduped|instrument_amount]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recon-core" / "src"))

import pandas as pd  # noqa: E402

from recon_core.bank import cms_reco as core  # noqa: E402
from recon_core.bank import sap_reco as sap  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cms-dir", required=True)
    p.add_argument("--sap-dir", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--aliases")
    p.add_argument("--date-order", default="auto", choices=["auto", "DMY", "MDY"])
    p.add_argument("--cms-amount-mode", default="entry_amount", choices=core.CMS_AMOUNT_MODES)
    p.add_argument("--sap-sheets", nargs="+", help='only read these SAP sheet names, e.g. --sap-sheets "CMS DATA"')
    p.add_argument("--no-auto-alias", action="store_true", help="do not map 'KANPUR UP 208 001' to 'KANPUR'")
    args = p.parse_args(argv)

    aliases = json.loads(Path(args.aliases).read_text(encoding="utf-8")) if args.aliases else {}
    config = core.RecoConfig(location_aliases=aliases, cms_amount_mode=args.cms_amount_mode,
                             date_order=args.date_order)
    try:
        result = sap.run_folders(args.sap_dir, args.cms_dir, config, auto_alias=not args.no_auto_alias,
                                sap_sheets=args.sap_sheets)
    except core.ReadProblem as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out = core.write_excel(result, args.out)

    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:,.2f}".format)
    print(f"SAP rows: {len(result.bank):,}   CMS rows: {len(result.cms):,}   cms_amount_mode={args.cms_amount_mode}")
    print("\n=== Summary by status ===")
    print(sap.counts(result).to_string())
    print("\n=== Whole-period view: totals per location + flag across all dates ===")
    print(sap.period_counts(result).to_string())
    off = result.period[result.period["Status"] != core.MATCHED]
    if len(off):
        print(off[["Location", "Normalized Flag", "SAP Total", "CMS Total", "Variance", "Status"]]
              .to_string(index=False))
    if len(result.exceptions):
        print(f"\n=== Exceptions (first 30 of {len(result.exceptions)}) ===")
        cols = ["Value Date", "Location", "Normalized Flag", "SAP Total", "CMS Total", "Variance", "Status"]
        print(result.exceptions[cols].head(30).to_string(index=False))
    print("\n=== Diagnostics ===")
    for line in result.warnings or ["no warnings"]:
        print(f"  WARNING: {line}")
    d = result.diagnostics
    for section in d["Section"].unique():
        part = d[d["Section"] == section]
        print(f"  [{section}]")
        for _, r in part.head(12).iterrows():
            print(f"    {r['Item']}  {r['Detail']}".rstrip())
        if len(part) > 12:
            print(f"    ... {len(part) - 12} more (see Diagnostics sheet)")
    print(f"\nWritten: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
