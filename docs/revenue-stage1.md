# Revenue reco stage 1: OBR vs EMSIS (ZEMSIS119)

What the module does, in the order it does it. Code: `recon-core/src/recon_core/revenue/stage1.py`.

## Inputs (data contract)

Both reports are uploaded as exported (`.xlsb`, `.xlsx`, `.xls` or `.csv`). The reader finds the
header row by name (title lines above it are fine), keeps every cell as text, and converts only
the columns below. Money is held as integer paise and durations as hundredths, so totals are exact.

| Logical field | OBR header | EMSIS header | Required |
| --- | --- | --- | --- |
| Release order | `Release Order` | `Release order` | yes |
| Agreement ID | `Agr ID` | `Agr Id` | yes |
| Net amount | `Net Amount` | `Net Amount` | yes |
| Duration | `Total Duration` | `Duration` | yes |
| Month | `Year Month` | `Year Month` | yes |
| Deal type group | `Deal type Group` | `Deal type Group` | yes |
| GL account | `GL Account` | `GL Account` | yes |
| Playing channel ID | `Channel ID` | `Playing Channel ID` | yes |
| Display only | Channel Name, Deal type Name, GL Account Desc, Agency Name, Adv Name, Currency, Invoice type Desc, Bill No | Playing Channel, Deal type Name, GL Description, Agency Name, Adv Name, Currency, Invoice Type, Bill no | no |

Column maps live in `recon-core/src/recon_core/sources/revenue.py`; a renamed export column is a
one-line change there.

## Checks before matching (a failed check stops the run)

- All required columns present; IDs and amounts readable (bad cells are reported with sheet row numbers).
- One `Year Month` per file, and the same month in both files.
- Warning (not an error): rows with no Release Order and no Agreement ID.

## Steps

1. **Key** = `RO&AgrID`, blank = 0 (`4348&0`, `0&42145`, `946&39703`).
2. **Value rules** (fixed in the engine, `stage1.Logic`; both files; runs record the logic they used):
   - **Brand Placement**: Comm / Commercial type Name or Deal type Name *contains* "Brand Placement"
     and Net Amount is 0, so ER Net Amount is used. "Brand Promotion…" is not affected. This is what
     Finance's June and July sheets do (July: 10 rows, Rs 1,89,240, are marked only in Comm Type Name).
   - **Duration**: only rows whose rate type (`UOM DES` in OBR, `Rate/UOM ID` in EMSIS) is
     "Rate / 10 Sec" or "Rate / Count" are compared. CPM / CPV rows carry impressions and views.
   - **Old runs**: runs made before these rules have no `logic` in their summary and are rebuilt with
     `LEGACY` (no Brand Placement fill, every row's duration).
3. **Exclusions**: active rule set, top to bottom, first match wins, same rules on both files.
   The defaults (version 3; earlier versions found international stations by playing channel) reproduce Finance's June tabs:
   - Gaana (Deal type Group)
   - In-House (Comm Type Name, Rs 0 rows that Finance keeps on its Gaana tab)
   - Brand licensing (Deal type Group)
   - Deferred revenue (GL 24000601)
   - Doha & Bahrain (sourcing station DOHA MIRCHIONE 89.6, BAHRAIN MIRCHI 104.2)
   - New Jersey (sourcing station MIRCHI NEW JERSEY 92.7 FM)

   International stations are matched on the **sourcing station name**, because EMSIS sometimes
   leaves the Source Channel ID at 0. Currency is the cross-check: their rows are billed in BHD, QAR or
   USD, and an INR row from one of them raises a warning. Foreign currency alone does not make a row
   international: Indian business billed in USD (e.g. Digital Platform via CORPORATE MIRCHI) stays in.
4. **Missing ID**: rows with neither ID are listed separately, never dropped.
5. **Compare** per key: sum amount and duration on each side, then status:

   | Status | Rule |
   | --- | --- |
   | Only in OBR / Only in EMSIS | key exists on one side only |
   | Amount difference | abs(gap) > rounding limit (default Rs 10) |
   | Duration difference | amount within the limit but duration differs |
   | Rounding | 0 < abs(gap) <= limit, same duration |
   | Matched | same amount and duration |

   `zero_value` flags keys that are Rs 0 and duration 0 on every side present.
6. **Control totals** (all must tie):
   - per side: as exported + Brand Placement fills = amount used;
   - per side: duration as exported - CPM / CPV = duration used;
   - per side: file = counted + excluded + missing ID;
   - counted rows and amount = totals across keys;
   - total gap = sum of key gaps.

## Final EMSIS download (Finance's worked file, columns A to BP)

- **Layout**: the 68 columns of Finance's worked ZEMSIS119 file (`revenue/final_emsis.py`).
  - 52 come straight from the EMSIS export.
  - Derived: Sl.No., FY (e.g. FY27), Month, Quarter (Q1 FY27), Seconds (blank on CPM / CPV), Net
    Amount (with Brand Placement; filled cells highlighted), and B-Basis (the row's Source Channel, as in Finance's file).
  - Blank, as in Finance's file: Fi Year, Telecast Date, Segment, Final Category, Classification A/B,
    Frequency Code, A-Basis, A Sl.No., Top 8/27 Stations, Vertical Code.
- **Tabs**: the main sheet, then Finance's tabs:
  - GL not considered (deferred revenue)
  - Excluded (brand licensing)
  - Gaana (Gaana + In-House)
  - BHD_QAR
  - NJ
  - Notes (totals, Brand Placement fills, file hash)
- **June check against Finance's file**: every tab matches row for row on all 68 columns, with these
  differences:
  - The Hub keeps EMSIS's full advertiser name, where Finance's sheet shortens 152 of them.
  - The Hub fills 3 Brand Placement rows (Rs 80,955, key `452&39676`) that Finance left out.
- **Why Finance's sheet totals Rs 31.24 Cr**: it also contains 27 hand-typed rows (Rs 2.60 Cr, no
  bill number) that repeat amounts already billed for 20 keys. Finance's own Reco sheet, like the Hub,
  shows Rs 28.65 Cr.

## Review and sign-off

- Every Amount or Duration difference needs a decision (Accepted / Needs fix) before submit.
- Maker submits; a different person with the checker role approves or sends back with a reason.
- Approved runs are locked. Every action is written to the append-only `audit_log`.
- Each run stores the rule snapshot and file hashes; the Excel is rebuilt from the stored files.

## June 2026 reference result (golden test)

- **Totals**: OBR Rs 28,64,60,573.94 vs EMSIS Rs 28,64,60,868.03 counted; gap Rs -294.09. These equal
  the grand totals of Finance's Reco sheet, and every key equals it (2,386 OBR, 2,346 EMSIS).
- **Brand Placement**: filled 41 OBR rows (Rs 13,21,077.66) and 63 EMSIS rows (Rs 13,21,077.68).
- **July 2026 (Finance's July sheet)**: the main sheet equals Finance's, Rs 23,08,24,864.32. Finance
  also moved the 64 Rs 0 rows of Release Order 6379 (RJ Mention, Marketing) to its Gaana tab; the Hub
  keeps them on the main sheet.
- **Duration**: 55 CPM / CPV rows per side are not compared. Finance's Reco sheet still sums every
  row, so 32 keys show a different duration there.
- **Statuses**: 2,260 matched, 84 rounding, 2 amount differences (`2994&0` Rs -218.88, `4748&0` Rs
  -11.52), 40 only in OBR (all Rs 0).
- **Excluded rows**:

  | Rule | OBR | EMSIS |
  | --- | ---: | ---: |
  | Gaana | 171 | 171 |
  | In-House | 1,010 | 313 |
  | Brand licensing | 5 | 5 |
  | Deferred revenue | 10 | 10 |
  | Doha & Bahrain | 144 | 127 |
  | New Jersey | 123 | 117 |

- **Earlier logic**: `LEGACY` still gives Rs 28,51,39,496.28 vs Rs 28,51,39,790.35.
