"""Dry-run the Bank (cumulative) vs CMS reconciliation on two folders of statements.

    python scripts/test_cms_bank_reco.py --bank-dir <path> --cms-dir <path> --out <output.xlsx>
        [--cms-amount-mode entry_amount|entry_amount_deduped|instrument_amount]
        [--aliases aliases.json]   # {"BKC": "MUMBAI", ...}  applied to both sides
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recon-core" / "src"))

import pandas as pd  # noqa: E402

from recon_core.bank import cms_reco as reco  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bank-dir", required=True)
    parser.add_argument("--cms-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--cms-amount-mode", default="entry_amount", choices=reco.CMS_AMOUNT_MODES)
    parser.add_argument("--aliases", help="JSON file: {alias: canonical location}")
    args = parser.parse_args(argv)

    aliases = json.loads(Path(args.aliases).read_text(encoding="utf-8")) if args.aliases else {}
    config = reco.RecoConfig(location_aliases=aliases, cms_amount_mode=args.cms_amount_mode)
    try:
        result = reco.run_folders(args.bank_dir, args.cms_dir, config)
    except reco.ReadProblem as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out = reco.write_excel(result, args.out)

    pd.set_option("display.width", 200, "display.max_columns", 30, "display.float_format", "{:,.2f}".format)
    print(f"Bank rows: {len(result.bank):,}   CMS rows: {len(result.cms):,}   cms_amount_mode={config.cms_amount_mode}")
    print("\n=== Summary by status ===")
    print(result.counts().to_string())
    if len(result.exceptions):
        print(f"\n=== Exceptions (first 25 of {len(result.exceptions)}) ===")
        cols = ["Value Date", "Location", "Normalized Flag", "Bank Total", "CMS Total", "Variance", "Status"]
        print(result.exceptions[cols].head(25).to_string(index=False))
    print("\n=== Diagnostics ===")
    if result.warnings:
        for line in result.warnings:
            print(f"  WARNING: {line}")
    else:
        print("  no warnings")
    d = result.diagnostics
    for section in d["Section"].unique():
        part = d[d["Section"] == section]
        print(f"  [{section}]")
        for _, r in part.head(15).iterrows():
            print(f"    {r['Item']}  {r['Detail']}".rstrip())
        if len(part) > 15:
            print(f"    ... {len(part) - 15} more (see Diagnostics sheet)")
    print(f"\nWritten: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
