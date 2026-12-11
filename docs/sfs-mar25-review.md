# SFS Mar'25 workbook — review against the four requirements

Source: `SFS_Mar25.xlsb` (44 tabs), read on 29 Oct 2026. All amounts are ₹ lakhs, as printed, unless noted.
"Displayed" means rounded to 2 decimals, which is what a reader adds up.

## How the workbook hangs together

```
SAP Raw TB Mar25 (GL balances, several "cuts" side by side; column H = current, 16.5.25)
   │ VLOOKUP by GL (range B13:H628 — exactly full today)
   ▼
ENIL TB  — SAP TB (F) + Memo adjustments (G, from Memo!E) = Net Balance (H)
   │ SUMIF by GL, then ROUND(/1e5, 2) per GL
   ▼
Grouping — every GL tagged with note no. (A), caption (D), FSLI (N–Q); balance in lakhs (H)
   │ SUMIF by the note's caption text  (or by note number for PPE/ROU/CWIP/intangibles)
   ▼
Notes sheets (Notes 3-8, Note 9, Notes 10-11 & 13-18 & 26-31, Notes 14&19-21)
   │ direct cell links
   ▼
Balance sheet · Profit and loss statement · SOCIE II · Cash Flow_1 (via cash flow wkg)
```

Things that matter for automation:

- **Captions are the join key.** Notes pull from Grouping by matching the caption text in column A exactly (SUMIF ignores case, but spaces count). A caption that drifts by one space quietly returns 0.
- **Rounding happens per GL** (`ROUND(.../1e5, 2)` on each of ~712 GLs), so Grouping totals 0.06 lakh instead of 0. This is the root cause of the ±0.01 plugs below.
- **TB coverage is complete today.** Every SAP GL with a balance is in ENIL TB, every ENIL TB GL is in Grouping, and Grouping agrees with ENIL TB GL by GL.
- **The SAP Raw lookup range is fixed at rows 13–628**, which is exactly full (616 GLs). One extra GL in the next TB would silently drop out.

---

## 1. Casting of subtotals (BS, P&L, notes)

I checked 90+ totals by adding the displayed lines. The Balance Sheet and P&L faces cast. The problems are in the notes.

### Real casting failures (not rounding)

| Where | What's wrong |
|---|---|
| Note 5 CWIP, Mar-25 column | Opening 86.25 + additions **0** − capitalised 1,301.41 = −1,215.16, but the closing shows 526.32, linked straight from the BS. The additions line was never filled; it should be **1,741.48**. |
| Note 5 CWIP ageing, Mar-25 | All zeros, though CWIP is 526.32. |
| Note 27 Other current liabilities, Mar-24 column | Shows **Employee dues 2,237.77** but the total (4,020.67) excludes it. The same 2,237.77 is already in Note 26. Either the line is a duplicate that shouldn't print, or the total is wrong. |
| Revenue note: disaggregation | The Mar-25 column is blank (Total (A) = 0) while revenue from contracts is 52,263.14. Mar-24 is filled (50,664.68 vs 50,664.67, 0.01 off). |
| Revenue note: contract liabilities roll-forward | The Mar-25 closing of 2,847.52 doesn't agree to Note 27 contract liabilities of **4,340.83** (off by 1,493.31). The Mar-25 movement lines (−2,913.20, +2,839.20) are copies of the Mar-24 figures. |
| Revenue note: contract assets roll-forward | The Mar-25 opening of 118.83 is the gross figure, but the Mar-24 closing was 62.18 net. "Less: invoices raised" is a balancing figure (233.93) and carries the wrong sign. |
| Note 14 trade receivables ageing | The table titled "as at March 31, **2024**" holds Mar-24 data (22,170.12 gross). The "2023" table holds Mar-23 data. **There is no Mar-25 ageing** (Mar-25 gross is 20,991.95). The ECL table is also Mar-24 data. |
| Note 25 trade payables ageing | Same issue: "as at March 31, 2024" totals 21,120.18 (the Mar-24 balance), and there's no Mar-25 ageing (13,984.95). |

### Rounding-level casting differences (0.01)

| Where | Shown | Lines add to |
|---|---|---|
| Note 3 PPE Mar-25: Gross opening total | 14,712.27 | 14,712.26 |
| Note 3 PPE Mar-25: Gross closing / Dep for year / Acc dep closing / NBV | 15,336.06 / 1,403.23 / 10,073.43 / 5,262.62 | 15,336.07 / 1,403.24 / 10,073.44 / 5,262.61 |
| Note 3 PPE Mar-24: Gross closing / Dep / NBV | 14,712.26 / 1,163.49 / 5,423.96 | 14,712.25 / 1,163.48 / 5,423.97 |
| Note 3 rows across (opening + additions − disposals) | Leasehold improvements, Computers, Furniture, Motor vehicles each off by 0.01 | |
| Note 3 opening vs last year's closing | Office equipment 122.89 vs 122.88; total 14,712.27 vs 14,712.26 | |
| Note 4 ROU Mar-25 closing: Transmission / Vehicles / Total | 5,843.52 / 60.49 / 11,398.07 | 5,843.53 / 60.48 / 11,398.08 |
| Note 9 non-current investments | 9,945.84 | 9,945.83 |
| Note 12A DTA liabilities | 7,090.38 | 7,090.39 |
| Note 21 retained earnings Mar-25 (and SOCIE II) | 53,717.90 | 53,717.89 |
| Note 25 trade payables Mar-24 | 21,120.19 | 21,120.18 |
| Tax note Mar-24 vs P&L face | 636.76 (note) | 636.77 (face has +0.01) |
| Cash flow Mar-24: CGO / investing / net change | 13,719.42 / −5,106.66 / 5,511.29 | 13,719.41 / −5,106.67 / 5,511.31 |

### Plugs

**67 formulas** across the statements and notes end in a typed adjustment, mostly ±0.01 (one is +0.2, one +0.13, one −0.04). Examples:
- BS Mar-24 total current liabilities `-0.01`. The Mar-24 BS is still out by ₹178.
- P&L Mar-24 tax `+0.01` and EPS `-0.01`. The EPS formula gives **5.90**, but it's shown as **5.89**.
- SOCIE II total other equity `-0.01`, both years. The Mar-25 total of 72,570.05 is then 0.01 short of the BS figure of 72,570.06.
- Note 3: `-0.01`, `-0.005` and `-0.02` plugs.

The fix is to aggregate in rupees and round once per printed line, with a stated rounding rule, instead of hand plugs.

### Errors on the face / in live notes

- **BS row 48 Deferred tax liabilities: `#REF!` in both years.** BS row 47 "Others" is `#REF!` for Mar-24.
- Notes 14&19-21: the second "Breakup of security details" block has `#REF!` (B33/B35).
- Checks tab: Investment property (Mar-24) and Goodwill rows are `#REF!`.

---

## 2. Note references: face ↔ notes

**Amounts tie.** Every BS and P&L figure equals the note total it links to, in both years. The only exception is SOCIE II other equity, which is 0.01 out.

**Note numbers don't tie.** The numbers printed on the face (column B) don't match the note headings the figures come from:

| Face line | Number on face | Heading in the notes |
|---|---|---|
| Provisions (current) | 28 | **NOTE 27**: Provisions (current). 27 is also used for Other current liabilities. |
| Revenue from operations | 29 | **NOTE 26** |
| Other income | 30 | **NOTE 27** |
| Employee benefits expense | 31 | **NOTE 28** |
| Finance costs | 32 | **NOTE 29** |
| Depreciation and amortisation | 33 | **NOTE 30** |
| Operating and other expenses | 34 | **NOTE 31** |
| Tax expense | 35 | **NOTE 32** |
| BS "Others" (non-current fin. liabilities) | blank | Links to a stale **NOTE 19** block; 19 is Other current assets on the face. |
| BS Deferred tax liabilities | 24 | 24 is also Lease liabilities (current). Notes 14&19-21 has a "NOTE 21: DTL" block, but 21 is Other equity. |
| BS zero lines: "Others" (row 18), "Deferred tax assets (net)" (row 22) | 9 and 14 | Duplicate numbers. They only matter if these rows print. |

Every P&L note heading is 3 behind the face.

**Other numbering and reference issues:**
- Face note numbers are chained formulas (`=B21+1`), so inserting a row renumbers everything after it.
- Exceptional items (Note 47) and EPS (Note 41) refer to notes not in this workbook.
- Two notes are both headed "NOTE 13", one of them a stale trade-receivables block.
- Cross-references inside the notes disagree: gratuity is "Refer Note 38" in one place and "Refer Note 37" in another. The P&L has a stray line "Profit on Sale of Long Term Investment (Refer Note 33)" with no amounts.
- P&L row 24 is labelled "Profit before exceptional items and taxation", but it is the figure **after** exceptional items.

**SOCIE II:**
- Profit, OCI and dividends tie to the P&L and Note 21.
- The Mar-25 table has a row "Restated balance as at April 1, **2023**".
- The Mar-24 table shows a separate OCI reserve column (closing −74.54), but the Mar-25 opening folds it into retained earnings (53,266.58 = 53,341.12 − 74.54). Pick one presentation.
- The old **SOCIE** tab (dates 2020–2022, old signatories) is obsolete.

---

## 3. TB versions: what exists today and what the comparison should do

`SAP Raw TB Mar25` already keeps six cuts side by side, with hand-built difference columns:

| Cut | Column | GL rows | GLs changed vs the previous cut |
|---|---|---|---|
| First cut | M | 615 | — |
| Second cut | O | 615 | 25 (GST input/output ±1,300 lakhs, bank reclasses) |
| Cut 3 | Q | 615 | 7 |
| Cut 5 | S | 615 | 27 (HDFC bank vs unclaimed-credit reclass ±15,600 lakhs) |
| 7.5.25 | U | 616 | **373**. Revenue −18,319 lakhs and trade payables +9,645 lakhs: looks like a fresh period, not a tweak. |
| 16.5.25 (current, feeds ENIL TB) | H | 616 | 43 (trade payables −1,349, salaries −988, debtors +946, employee dues +844) |

**Problems with the current method:**
- The difference columns use mixed signs: N, P and R are new − old, but **T is old − new**, and V is old − new against H.
- Only two of the cuts carry a date.
- Nothing rolls the changes up to the statement lines.

**What a comparison output should give** (previous TB vs new TB):
1. **GL level:** each GL marked new, dropped, changed or unchanged, with old, new and difference (new − old), plus the Grouping caption and note number.
2. **Statement level:** differences rolled up to each note caption, face line and note total, as the printed (rounded) lakh figure changes. This shows which pages of the SFS move.
3. **Hard stops:**
   - the TB doesn't balance to 0;
   - a GL with a balance is missing from Grouping (it would fall out of the statements);
   - a GL is beyond the lookup range.
4. **Highlighting:** colour new, dropped and changed GLs, and the face lines whose printed figure changes.

---

## 4A. Cash flow rows 12–29: names vs notes

To drive the cash flow by name, each line has to carry the exact caption used in the notes (and in Grouping). Today:

| CF row | Cash flow caption | Note caption it comes from | Same text? | Amount |
|---|---|---|---|---|
| 12 | Depreciation and amortisation expenses | P&L / D&A note title | ✅ | ties |
| 13 | Interest income on fair valuation of deposits | Other income: "-On fair valuation of deposits" (under "Interest income") | ❌ | ties (2.37) |
| 14 | Finance costs | P&L: Finance costs | ✅ | ties |
| 15 | Provision no longer required written back | Revenue: "Provision no longer required written back" | ✅ | **367.41 vs note 256.32**: adds a 111.09 unclaimed-credit GL |
| 16 | Unclaimed credit written back | Other income: same | ✅ | ties (43.03) |
| 17 | Interest on corporate fixed deposits | "Interest on corporate fixed deposit and others" | ❌ | ties (1,033.14) |
| 18 | Gain on termination and modification of lease -Ind AS 116 | same caption (256.13) **plus** "Profit on rent waiver received - Ind As 116" (4.95) | ✅ / ❌ | 261.08 = two note lines |
| 19 | Gain on fair value of investments | "Gain on fair value of investment " (singular, trailing space) | ❌ | ties (732.40) |
| 20 | Profit on sale of current investments | "Profit on sale of current investments " (trailing space) | ❌ (space) | ties (869.24) |
| 21 | Exchange (gain) / loss | "Net loss on foreign currency transaction" (expense) and "Gain on foreign currency transaction" (income) | ❌ | 13.49 (net) |
| 22 | Interest income on income tax refund | "-On Income tax refund" | ❌ | ties (288.24) |
| 23 | Loss/ (Gain) on sale of property, plant and equipment and investment properties | "Loss on sale of property, plant and equipment" and "Profit on Sale of Fixed Assets (net)" | ❌ | 14.56 (net) |
| 24 | Property, plant and equipment written off | same | ✅ | ties (12.52) |
| 25 | Interest income on others | "-On others" | ❌ | ties (23.68) |
| 26 | Doubtful Deposits written off | no note line | — | 0 |
| 27 | Provision/(Reversal) of impairment recognised in earlier years | no note line | — | 0 |
| 28 | Provision/ (reversal) for doubtful debts (net) | "Provision for doubtful debts" and "Provision for doubtful debts withdrawn" | ❌ | 256.30 (net) |
| 29 | Bad debts written off | same | ✅ | ties (111.69) |

**Six of 18 match exactly.** For name-based logic, every cash flow line needs either the exact note caption, or an explicit list of captions it nets. Six lines are many-to-one: 15, 18, 21, 23 and 28 net two captions, and row 15 adds a GL that isn't on its note line. Leading dashes, double spaces and trailing spaces in the note captions should be cleaned first.

Other cash-flow issues:
- Header row 4 still reads "October 31, 2024 / 2023", from the Header tab. The cash flow wkg headers have the same problem.
- The footnote "Includes ₹ 4,724.81 lakhs in bank balances held in trust" is stale: Mar-25 current-account balances are only 628.53. Note 15(b) has the same text.
- The Mar-24 column (E) is typed values, not formulas. Its formula twin (H) differs in places: 17,290.10 vs 17,290.09, 32.51 vs 32.50.
- The cash flow wkg has `#REF!` in Goodwill (row 19). That breaks its own proof total (row 45), so the wkg no longer checks itself.
- An old S.R. Batliboi signature block and an Ind AS 7 table sit below the statement, both with `#REF!`.

## 4B. Working-capital sign rule (rows 36–47)

Rule: for an asset, Mar-25 > Mar-24 gives a negative figure. For a liability, Mar-25 > Mar-24 gives a positive figure.

| Row | Line | BS Mar-25 | BS Mar-24 | Change | Expected sign | Shown | Sign OK? |
|---|---|---|---|---|---|---|---|
| 36 | (Increase) in trade receivables | 16,318.27 | 17,809.40 | −1,491.13 | + | +1,109.65 | ✅ (difference: provision, bad debts and FX added back) |
| 37 | Non-current other financial assets | 2,224.58 | 2,196.83 | +27.75 | − | **+23.53** | ❌ (26.05 interest income folded in) |
| 38 | Other bank balances | 12.80 | 12.77 | +0.03 | − | −0.03 | ✅ exact |
| 39 | Current other financial assets | 1,110.04 | 165.94 | +944.10 | − | −156.32 | ✅ (excludes accrued interest; **includes current loans**, BS row 31) |
| 40 | Other non-current assets | 7,034.74 | 7,042.84 | −8.10 | + | 0.00 | ⚠️ (the 8.10 is capital advances, sent to capex) |
| 41 | Other current assets | 4,481.79 | 3,580.11 | +901.68 | − | −901.68 | ✅ exact |
| 44 | Other current financial liabilities | 2,478.98 | 2,311.24 | +167.74 | + | **−939.48** | ❌ by the pure rule. Capex creditors (1,156.63 vs 49.41) are taken out; without them it fell 939.48. |
| 45 | Increase in trade payables | 13,984.95 | 21,120.18 | −7,135.23 | − | −6,743.15 | ✅ (write-backs, plus typed 29.38 and −11.02) |
| 46 | Other current liabilities | 5,408.31 | 4,020.67 | +1,387.64 | + | +1,387.64 | ✅ exact |
| 47 | Provisions (NC + current) | 1,584.87 | 1,326.76 | +258.11 | + | +239.26 | ✅ (OCI 18.85 removed) |

Notes on the rule:
- **Rows 36–40 aren't all current assets.** Rows 37 and 40 are non-current, row 38 is other bank balances, and Other current assets is row **41**. Rows 42–43 are zero lines.
- **The rule only works on the operating part of each balance.** Rows 37, 40 and 44 strip out investing items: accrued interest, capital advances and capex creditors. The rule needs the "adjusted" balance (as in Cash Flow_1 columns I/J), not the raw BS line. Otherwise it flags rows 37, 40 and 44 even though they're right.
- **The captions don't flip with the sign.** "(Increase) in trade receivables" is shown for a decrease, and "Increase in trade payables" for a decrease. Use "(Increase)/Decrease …" and "Increase/(Decrease) …".

---

## Other things found

### Dates left from October
The Header tab still says **October 31, 2024 / 2023**. This prints on:
- the Note 20/21 page header;
- the stale note blocks;
- Cash Flow_1 row 4;
- the cash flow wkg headers.

### Placeholders and stale text
- **Note 12B:** "(Net of provision of Rs. **XX** Lakhs …)".
- **Note 20:** "(Refer Note _)".
- **Note 6:** fair value as at Mar-25 blank, and the rental income table blank.
- **Note 9:** "aggregate value of impairment" blank for Mar-25 (Mar-24 is 1,569.96).
- **Note 9:** Entertainment Network Inc. is shown net for Mar-25 but gross less impairment for Mar-24.
- **Note 16:** lien text quotes ₹76,315,531 / ₹77,460,084, though margin money is 0.
- **Typos:** "Muthood", "Fiancial", "pricvate", "HBD Finacial", "0.84 Godrej" (should be 8.4?), "Impairement", "Refe Note".

### Stale blocks in live notes sheets
These have `#REF!`, negative values or old numbering, and need deleting or excluding from the print area:
- **Notes 10-11 & 13-18 & 26-31:**
  - Trade receivables "NOTE 13" (rows 76–130);
  - "NOTE 19/20/21/22" (rows 263–305), whose lease liabilities of 18,788.20 don't match the BS;
  - the related-party list (rows 182–193).
- **Notes 14&19-21:** "NOTE 19" and "NOTE 21 DTL".
- **Notes 3-8:**
  - ROU history from Mar-22 and Oct-23 (rows 35–50);
  - CWIP from 31-Mar-2017 (rows 72–74).

### Figures typed inside formulas worth confirming
- **Note 18 security deposits** and **Note 25 other trade payables** both carry **+3,106.03**, a ₹31 Cr reclass that lives only in the formulas. Without it, Note 18 security deposits would be −3,070.40.
- Fixed deposits of 620.00 (`31000000*2`).
- Deposits of 135.00.
- Group receivable of 813.05 − 350.
- MSME of 532.86.
- Dividend of 715.06.
- OCI tax at a typed 22.63% rate.
- Unclaimed credit of 43.03.
- Contract liabilities ±40 between lines.

### Deferred tax
In Note 12A, the movement column for deferred tax *assets* (−630.87) doesn't explain the change in those assets (−855.00). The MAT credit change (−225.70) sits in a separate column, and "Others" carries a +1.55 plug.

### GL control accounts (Checks tab)
- Inter-branch stock transfer: Vendor −1,412.99 lakhs and Debtor +1,408.46 lakhs (₹14 Cr each way, net −4.54).
- AUC control: +4.54 lakhs.
- Project material consumption: +310.83 lakhs.
- These accounts normally clear to nil, so they deserve a look.

---

## Open questions before building

1. **TB comparison inputs:** each new SAP TB export compared with the previous one, or the cuts already stacked in "SAP Raw TB"? Should Memo versions be compared too?
2. **Cash flow rows:** in your copy, are working-capital assets rows 36–41, as here, or 36–40? Should the sign check use the adjusted (operating-only) balances?
3. **Cash flow names:** should I propose the exact caption for each line, using the note caption as the master, and a mapping for the six many-to-one lines?
4. **Stale blocks:** are the old note blocks and the S.R. Batliboi section hidden or outside the print area, or do they print?
