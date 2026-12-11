"""Write synthetic OBR and EMSIS demo files into samples/ (no real ENIL data).

    .venv/bin/python samples/generate.py
"""

from pathlib import Path

from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, random_pair, write_report

HERE = Path(__file__).resolve().parent


def main() -> None:
    obr, emsis = random_pair(seed=2026, keys=300)
    # A few rows the exclusion rules should catch, on both sides.
    for rows in (obr, emsis):
        rows.append(Row(7001, 0, "15000.00", deal_group="Gaana"))
        rows.append(Row(0, 42237, "538876.47", deal_group="BRAND LICENSING", gl_account="57606400"))
        rows.append(Row(7002, 0, "175280.00", gl_account="24000601"))
    obr.append(Row(0, 0, "125000.00"))  # no RO and no Agreement ID -> Missing ID
    print(write_report(HERE / "demo_OBR_202606.xlsx", OBR, obr))
    print(write_report(HERE / "demo_EMSIS_202606.xlsx", EMSIS, emsis))


if __name__ == "__main__":
    main()
