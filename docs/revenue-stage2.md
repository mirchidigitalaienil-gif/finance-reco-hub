# Revenue reco stage 2: Final EMSIS vs SAP (Rev Dump)

Stage 2 checks that the month's billing reached SAP correctly. Adya's instruction: "the Final EMSIS report has
to validate with the SAP file … all the four parameters … use the dump file". Her four parameters, as she
defined them on Teams (22 Oct 2026):

| # | Parameter | Her words | In the Hub |
| --- | --- | --- | --- |
| 1 | **Frequency** | "PC - first 6 digits are frequency & we need to map stations against each" | Compared, both ways |
| 2 | **Vertical** | "PC ka 6 & 7 digits are Vertical or Category" | Compared, both ways |
| 3 | **Parent IO** | "Parent IO - against Order (PTOC report mapping)"; "if last 2 digits are 50 or last three digits r 111, use PTOC; otherwise use same order as Parent IO" | Compared, both ways |
| 4 | **Doc check** | "use document number & PC & map with different manual entry files" | Manual entries listed by document + PC; matched with her manual entry files in [stage 3](revenue-stage3.md) |

Location is not a parameter: it is the same as Frequency. Runs made before this (run #1 of July) still show it.

Code:
- Engine: `recon-core/src/recon_core/revenue/stage2.py`, `ptoc.py` (PTOC reader) and `stage2_excel.py` (outputs)
- API: `api/app/services/revenue_stage2.py` and `api/app/routes/revenue_stage2.py`
- Screens: `web/src/pages/stage2/`

The July numbers below are asserted by `recon-core/tests/test_stage2_july_golden.py`. It runs only where the
real files exist (see the last section).

## Inputs

A stage 2 run has four inputs:

1. **One stage 1 run**: its counted EMSIS rows (the Final EMSIS)
2. **One SAP Rev Dump upload**
3. **The month's PTOC upload**: required, because it changes every month
4. **The active masters version**

Like stage 1, a run is deterministic and can be rebuilt from the stored files (`services/revenue_stage2.recompute`).
Each run stores the logic it used (`summary.logic`), so runs made before PTOC rebuild as they were made.

**EMSIS side**: the stage 1 run's counted EMSIS rows. These are the Final EMSIS main sheet: after the exclusion
rules, without the Missing ID rows, and with Net Amount after the Brand Placement fill. Stage 2 reads two more EMSIS
columns, both optional and display-only for stage 1, so stage 1 results do not change:

| Logical field | EMSIS header |
| --- | --- |
| Profit centre | `Profit Center` (an error for stage 2 if the column is missing) |
| IO | `Internal Order` |

**SAP side**: the Rev Dump exactly as exported (18 columns; it can hold several months, e.g. Apr–Jul). Header
cells are compared with surrounding spaces stripped. The amount column has aliases, because its name changes between
exports (June ` Amt in loc.cur.`, July `Local Crcy Amt`).

| Logical field | Rev Dump header | Required |
| --- | --- | --- |
| Fiscal period | `Year/Month` (e.g. `2026/04`) | yes |
| Amount | `Local Crcy Amt` or `Amt in loc.cur.` or `Amount in LC` | yes |
| Profit centre | `Profit Ctr` | yes |
| Document type | `Type` (`SS` = manual) | yes |
| Order key source | `Document Header Text` | yes |
| Document | `DocumentNo` | yes |
| Order (IO) | `Order` | yes |
| Display | `Account`, `Description`, `G/L Acct Long Text`, `BusA`, `Text`, `Cost Ctr`, `Pstng Date`, `User Name` | no |

**PTOC** (SAP's Parent To Child IO report, `revenue/ptoc.py`):
- **Sheets**: the `Data` sheet (Parent IO number, IO Description, Budgeted Amount, Child IO Number, business area,
  dates) is preferred because it carries each Parent IO's description. A file with only the two-column pivot
  (`Child IO Number`, `Parent IO number`) also works.
- **Rows that are not IO numbers** (blanks, Grand Total) are skipped.
- **Child IOs with more than one Parent IO**: SAP lists some child IOs under two or more Parent IOs (July: 221).
  The **smallest Parent IO number** is used, which is what Finance's pivot of the report shows (checked on all 221).
  A warning lists them.

**Masters** (versioned; every run records the version it used):

| Master | What it holds |
| --- | --- |
| `frequencies` | PC first 6 characters → station name (her Freq Name), e.g. `P29022` → `Bangalore -2 (95)`. Imported from Adya's working file (sheet `Rev Dump_Final`) |
| `verticals` | Code → Category. Defaults: 01, 02 Radio; 03 MAE; 04 On Air Properties; 05 Concerts; 06 Multimedia; 07 Tv Properties; 08 Digital; 12 Original Content; 13 Marketing Tie-ups; 14 Catalyst; 15 Talent Management; 24–26 Digital Platform |
| `child_io_suffixes` / `child_io_types` | The child IO rule: IO type ends in `50` or `111`, or is `8012` (see Parent IO below) |
| `system_types` | SAP document types EMSIS posts (default `D1`, `D2`); any other Type is a manual entry (Adya: "Under Type exclude D1 & D2, rest are manual entries"). Runs made before this used `manual_types` (`SS`) |
| `io_parents`, `locations` | Kept only for runs made before PTOC |

Makers import the working file on the Revenue masters page; admins can also edit entries by hand. Both create a
new, audited version.

## Rules

1. **Period**: SAP's fiscal year starts in April, so July 2026 = `2026/04` (`fiscal_period`). Only this period's
   lines are compared; other periods are counted in the controls and listed.
2. **Profit centre** (10 characters), on both sides, e.g. `P290220300`:
   - **Frequency** = the first 6 characters: `P29022`
   - **Vertical** = the 6th and 7th digits after the `P`: `03`

   A blank or malformed profit centre goes to the item "No / invalid profit centre". It is listed, never dropped.
3. **Sign**: SAP revenue is a credit, so it is turned positive. Difference = EMSIS − SAP, the same as her
   "EMSIS Net Amount + SAP amount".
4. **Manual entries / Doc check**: SAP lines whose Type is not in `system_types` (D1, D2) are not part of any EMSIS bill.
   They are left out of the Frequency, Vertical and Parent IO checks and listed by DocumentNo + Profit Ctr (her
   `Doct_Check`). The bridge adds them back.
5. **Parent IO**, applied to SAP `Order` and to EMSIS `Internal Order`:
   - **The IO type is the first 4 digits** of the order. Her "last 2 digits are 50 / last three are 111" means
     the type ends in 50 or 111 (8650, 8750, 8350, 8150, 8950, 8111…). Read as the last digits of the full order
     number, it matches her file on only 252 of 1,363 orders.
   - **A child IO type** rolls up to the Parent IO listed in the month's PTOC. If PTOC does not list it, it is
     compared as its own number and flagged "Child IO not in PTOC".
   - **Any other order** is its own Parent IO. If PTOC lists it under a different Parent IO, it is flagged "In
     PTOC under another Parent IO", so a new child type does not go unnoticed.
   - **8012 is part of the rule** (confirmed with Finance, 23 Oct 2026). PTOC and her own file roll the 8012 orders
     up to 8011 parents: 66 July orders, ₹18.76 L. Without it they would stay under 66 child numbers.
   - **The EMSIS side rolls up too.** July has one EMSIS row on a child IO (`8750025363`, ₹12,000). Rolled up,
     it meets SAP on `8710020163`.
   - Only rows with an IO on either side take part. The IO's name is its PTOC description.
6. **Order level** (to explain a difference, no decisions): the order key comes from `Document Header Text`:
   - `EMSIS` + 9-digit RO + FY + period (20 chars) → `RO 6801`
   - `EMSIS` + 9-digit Agreement ID + period (16 chars) → `Agr 40012`
   - `MPING` + RO → `RO …`

   An EMSIS row joins on its RO if SAP posted against that RO, else on its Agreement ID if SAP posted against that,
   else on its RO (or Agreement ID when there is no RO).

## Statuses (per parameter and code)

| Status | Meaning | Needs a decision |
| --- | --- | --- |
| Matched | Same amount | no |
| Rounding | Gap ≤ rounding limit (default ₹10) | no |
| Difference | Both sides have it; gap above the limit | yes |
| Only in EMSIS | Billed, nothing in SAP for this period | yes, if above the limit |
| Only in SAP | Posted, not in the Final EMSIS | yes, if above the limit |

"EMSIS → SAP" lists codes found in EMSIS; "SAP → EMSIS" lists codes found in SAP. They are two views of one full
outer join. Each parameter is decided separately, so one RO short in SAP can show on all three. Codes missing from
the masters, IOs with a flagged order, and the blank profit centre are flagged.

## Controls (all must tie, or the run cannot be submitted)

- SAP file lines and amount = this period + other periods
- This period = system postings + manual entries; manual lines = lines across manual entries
- EMSIS amount = stage 1's EMSIS counted amount
- For each parameter:
  - EMSIS amount = Σ items; SAP amount = Σ items
  - Rows + lines = Σ item rows; difference = Σ item differences
  - For Parent IO: SAP total = lines with an IO + lines without
- Total difference = EMSIS − SAP system postings

**Bridge** (Summary sheet and the run page): EMSIS counted − differences = SAP system postings; + manual entries =
SAP revenue for the period.

## Sign-off and outputs

Same maker/checker rules as stage 1. Every Difference / Only-in item above the limit, on Frequency, Vertical or
Parent IO, needs a decision (Accepted / Needs fix). The checker must be a different person. An approved run is
locked. Everything is in the audit log.

- **Reco Excel**:
  - Summary: run info including the PTOC file and the child IO rule, the bridge, other periods, statuses, controls
  - One sheet each for Frequency, Vertical and Parent IO: EMSIS → SAP and SAP → EMSIS side by side, with decisions
  - Manual entries and By order
  - No profit centre, when there are any
- **Rev Dump Final**: the SAP dump as exported (every column, every period) plus her six yellow columns:
  - Frequency, Freq Name, Vertical, Category
  - Parent IO: by the rule above, using the run's PTOC
  - AA: first 4 digits of Order

## July 2026 reference (Adya's worked file; asserted by the golden test)

- **Rev Dump**: 24,611 lines (Apr–Jul). Period `2026/04`: 5,587 lines, −₹23,06,33,805.01.
- **Manual (SS)**: 137 lines, −₹81,476.
- **Parent IO**: the rule plus PTOC gives her Parent IO on **all 1,363 orders** of her file.
- **IO_Level**: **165 of 168** equal her difference. Residuals: 8011020005 ₹18,135, 8110001010 −₹3,699.85,
  8110001011 −₹395.18.
- **Frequency Check, SS excluded**: **66 of 74** stations equal her difference exactly, 69 within ₹1. Residuals:
  Jaipur -1 ₹1,39,440; Mysuru ₹69,795; Jaipur -2 ₹49,800; Surat -1 ₹18,135; Corporate −₹4,168.
  - The PTOC descriptions point at prebilling. Surat's ₹18,135 equals the manual entry 9920001872 "Prebill Rev
    VALENTINE CIN" on the same IO. Mysuru's ₹69,795 is IO 8610020015 "MYS_PREBILLING-RV UNIVERSITY_MYS".
  - Her adjustments look like the manual entry files of the doc check (open point 2).
- **Delhi**: the earlier ₹25 L gap is a manual reclass (SS). With SS out, Delhi differs only by RO 6801 (−₹535.50);
  the station total equals her −₹534.91.
- **Rev Dump Final**: her yellow columns are equal on every (Profit Ctr, Order). Her sheet holds the same lines
  re-sorted.
- **Not reproduced yet**: her Segment Check pivot covers Apr–Jul and has an "ERCU" column (open point 4).
- **In the Hub (run #2)**:
  - Difference ₹2,72,535.31; 15 items need a decision (Frequency 6, Vertical 5, Parent IO 4)
  - Run #1 is the earlier logic (Location, Parent IO list): 22 decisions

## Open points to confirm with Adya (built with the default shown)

1. **Doc check**: answered. Manual = any Type except D1 / D2; the files are matched in [stage 3](revenue-stage3.md).
2. **Segment Check**: July only, or April–July? What is "ERCU"? *Default: July only.*
3. **Rounding limit** per parameter. *Default: ₹10, as in stage 1.*

## Running the July golden test

Put the files in `~/ENIL-Data/revenue-reco/2026-07/` (outside the repo):

- The raw July OBR and EMSIS
- `Rev Dump_12.xlsx`
- `PTOC.xlsx`
- `Rev Dump_Jul26_Working.xlsb`

Then run `.venv/bin/pytest recon-core/tests/test_stage2_july_golden.py -v`. Names can be overridden with
`ENIL_JULY_OBR`, `ENIL_JULY_EMSIS`, `ENIL_JULY_SAP`, `ENIL_JULY_PTOC` and `ENIL_JULY_WORKING`.
