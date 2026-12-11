# Revenue reco stage 3: manual entries and the final revenue file

Stage 3 is the manual entries phase. Each month Finance gets 4–5 or more manual entry trackers from different
people. The Hub merges them, compares them with SAP's manual entries, and then builds the month's **final revenue
file**: Finance's Book7, the July block of the year-to-date revenue file. Adya's rules (Teams, 22 Oct 2026):

- "Under Type exclude D1 & D2, rest are manual entries"
- "In manual entry files, select only entries where GL code starts with 5"
- "Manual entry reco: Doct no & PC will get mapped with SAP entries (excl D1 & D2)"

A stage 3 run is built on **the month's stage 2 run**, which brings stage 1's Final EMSIS, the SAP dump and the
PTOC. So the three stages chain by month; a later "revenue close" page can show them as one flow.

Code:
- Engine: `recon-core/src/recon_core/sources/manual_tracker.py` (tracker reader), `revenue/stage3.py` (manual entry
  reco), `revenue/final_revenue.py` (final file), `revenue/mis.py` (MIS columns)
- API: `api/app/services/revenue_stage3.py` and `api/app/routes/revenue_stage3.py`
- Screens: `web/src/pages/stage3/`

## Inputs

| Input | Notes |
| --- | --- |
| The month's stage 2 run | Brings the Final EMSIS, the SAP dump (period lines) and the PTOC |
| Tracker files (any number, uploaded at once) | Finance's 30-column "Revenue adjustment entry Format" |
| Starting Sl.No. | The final file numbers rows from the start of the year (July 2026: 49,151). Prefilled from the latest earlier month's run |
| Rounding limit | Per item and per station (default ₹10) |

**Tracker files.** All use the same template: Document No, Profit Center (A Basis), GL Code, Amount, plus the details
(Release Order, Agr ID, Client, Agency, Brand, RO Category, Comm Type, Seconds, channel IDs…).
- The data sheet's name varies (`Format`, `DATA`, `Main DATA`, `May`). The reader finds it by its headers, whatever
  it is called; the other sheets (each person's SAP extracts and pivots) are ignored.
- Repeated header rows and blank rows inside the data are skipped.
- Each entry has both legs (revenue on GL 5…, balance sheet on GL 2… / 3…). **Only GL 5 lines are compared.**
- Signs are not consistent between files, so lines are paired on the amount as a number, and SAP's sign is used.

## Manual entry reco (3A)

SAP side: the period's lines whose Type is **not D1 or D2** (the "System document types" master). Tracker side: every
file's GL 5 lines, merged.

Lines are paired in this order:

| Level | Same | Result |
| --- | --- | --- |
| 1 | document + PC + GL + amount | Matched (or Sign reversed) |
| 2 | document + PC + amount | Matched (or Sign reversed) |
| 3 | document + amount, other PC | PC differs |
| 4 | PC + GL + amount, other document | Document differs |

Then, per SAP document + profit centre:

| Status | Meaning | Needs a decision |
| --- | --- | --- |
| Matched | Same amount, same sign | no |
| Sign reversed | Tracker = −SAP; SAP's sign is used | no, shown |
| PC differs | The tracker has the line under another profit centre; SAP's is used | yes |
| Document differs | The tracker has the lines under another document number | yes |
| Amount difference | The amounts differ | yes |
| Only in SAP | Posted in SAP by hand, in no tracker | yes |
| Only in trackers | In a tracker, not posted in SAP for the period | yes, above the rounding limit |

The same document + PC + GL + amount in two files is flagged as a duplicate. Controls: each file's rows = GL 5 +
other + skipped; the SAP manual total and the tracker GL 5 total each equal the sum over statuses.

## Final revenue file (3B)

The file has **80 columns**:
- **Book7's 72**: the 68 Final EMSIS columns, then `Pre-billing `, `Spl Discount Amount`, `Other Adjustment` and
  `Revenue`.
- **8 more after Revenue**, which Adya asked for on 26 Oct 2026; see "Columns after Revenue" below.

Rows come in three blocks:

| Block | Rows | Revenue |
| --- | --- | --- |
| **Billing** | The Final EMSIS main sheet, same order | Net Amount, except where a proposal changes it |
| **Manual entry** | One per SAP manual line (except a reclass that is reversed) | −SAP amount, with PC and GL from SAP; other details from the paired tracker line. A re-class line goes in `Other Adjustment`, all others in `Pre-billing ` |
| **Reversal** | Copies of a reclassed station's billing rows | Negated |

**Proposals.** These make the final file equal SAP on every station. Each is listed on the Adjustments tab with its
reason; the maker accepts or rejects each, and the file is rebuilt straight away. Until decided, a proposal is
applied. Zeroing is only proposed inside stations whose stage 2 Frequency item is a difference; the foreign-currency
true-up applies to every non-INR order.

| Kind | When | What it does |
| --- | --- | --- |
| Revenue = SAP (foreign currency) | Any order billed in a currency other than INR whose rupee amount differs in SAP (Adya: "other than INR curr, number will be picked up from SAP; check only in EMSIS final report") | `Other Adjustment` = SAP − EMSIS on the order's largest row |
| Not booked in SAP: revenue 0 | EMSIS > SAP and some of the order's Brand Placement rows add up exactly to the gap | Those rows carry revenue 0 |
| Station reclass: reverse billing rows | An SAP manual line with no tracker line takes revenue off a station (July: the Orange FM reclass) | The station's billing rows are copied with revenue negated, except a row or one agreement's rows equal to what is left (July: the ASI Revenue deal). Rejected: one manual row instead |

**MIS columns** are filled from the masters (imported from an earlier final file on the Masters page):
- Frequency Code = PC first 6; A-Basis = its station; A Sl.No., Classification - A, Top 8/27 Stations = that
  station's attributes
- Vertical Code = PC digits 6–7 as a number; Segment = the vertical's Category
- B-Basis = the station of the Sales Team Name; Classification-B = that station's classification
- Final Category = from RO Category Name, with per-advertiser overrides

**Controls and tie-out.** The blocks add up to the total; per station, the file's revenue = SAP's revenue (all
types) within the rounding limit. What is left is listed on the Station tie-out tab.

**Columns after Revenue** (Adya, 26 Oct 2026):

| Column | Billing rows | Manual entry rows | Reversal rows |
| --- | --- | --- | --- |
| Remarks | Foreign currency: `Foreign currency difference (Document - 8030011924)`, the SAP document that booked the order; zeroed rows: `Not booked in SAP: revenue 0 (Brand Placement)` | blank | `Station reclass reversal (Document - 9920002056)` |
| GC/Non GC, SB/PT/Nu/Inter/Exter, Classification New, Central/State Govt | blank until Adya gives the rule or a filled file | blank | blank |
| Document Number | SAP system document(s) of the row's order (by RO / Agr ID) | SAP manual document | reclass document |
| IO Mapping (Parent IO) | Parent IO of the row's Internal Order (stage 2's PTOC mapping); blank when the row has no IO | Parent IO of SAP's Order | as the billing row |
| Manual Entry Tracker | blank | `Jul'26 Manual Entry` | `Jul'26 Manual Entry` |

July: all 15,929 billing rows except 514 have a Document Number. The 514 (₹2.14 Cr) are orders SAP did not post
under their RO or Agr ID. Only 1,601 billing rows (event orders) carry an Internal Order, so only they have a
Parent IO.

**Merged manual entries.** Every line of every tracker uploaded (both legs, GL 5 and GL 2/3), in Finance's 30-column
template (`Sr. No.` … `Commercial type ID`):
- files are in upload order and rows in file order; `Sr. No.` is renumbered 1..N; amounts are as typed
- then four columns: `File`, `File row`, `Revenue line (GL 5)` and `Reco status`
- it is a download of its own on the run page ("Manual entries (merged)"), and the sheet "Manual entries Jul'26" in
  the final revenue file
- July: 222 lines (Sudhir 126, Sudip 12, Kunal 39, Manan 45)

**Workbook sheets:** "Final revenue Jul 2026" (the 80 columns), "Manual entries Jul'26", Adjustments, Manual entry
reco, Station tie-out, Notes.

## July 2026 (the four trackers: Sudhir, Sudip, Kunal, Manan)

- Trackers: 136 GL 5 lines (Sudhir 63, Sudip 12, Kunal 21, Manan 40). SAP manual (Type SS): 137 lines, −₹81,476.
- Reco: Matched 25, Sign reversed 33, PC differs 2 (Kunal's 9920001865 is under Bangalore -1, SAP has Bangalore -2),
  Document differs 1 (influencer accruals 9920002192), Amount difference 1, Only in SAP 4 (the Orange FM reclass
  on 3 stations and a ₹14,000 provision), Only in trackers 1.
- Proposals: 5 foreign-currency true-ups (ROs 8242–8250), 3 zeroed Brand Placement orders (ROs 452, 4127, 3742) and 3
  reclass reversals (Nagpur -2, Kanpur -2, Lucknow -2; 329 rows).
- Final file: **₹23,06,33,338.03, equal to Book7 to the paisa**; same blocks (manual 134 rows, reversal 329 rows).
  Every station ties except Delhi −₹534.91 (RO 6801, also left as is in Book7).
- Differences from Book7 that remain are Finance's hand edits (some RO Name / Adv Name / Seconds cells, 18 IO
  descriptions) and 64 ₹0 rows of RO 6379 that Finance moved to its Gaana tab. They are listed in the golden test.

## Open points to confirm with Adya (built with the default shown)

1. **Reclass reversal**: is "reverse every billing row on the station except the ASI Revenue deal" the rule, or does
   the reclass list its ROs? *Default: proposed as above; the maker confirms.*
2. **Zeroing**: is it always "Brand Placement rows SAP did not book"? *Default: proposed only for exact matches.*
3. **Influencer accruals**: where do their details come from when Sudhir's tracker covers only part? *Default:
   manual rows from SAP, details from the tracker lines found under the other document.*
4. **Other Adjustment sign**: Book7 is inconsistent; we use SAP − EMSIS (Revenue = Net + adjustment).
5. **Sl.No.**: continue the year-to-date numbering? *Default: yes, from the run's starting number.*
6. **Doc No**: answered. The `Document Number` column after Revenue.
7. **The 4 classification columns** (GC/Non GC, SB/PT/Nu/Inter/Exter, Classification New, Central/State Govt): what
   decides each? Left blank until she shares a filled file or the rule; they will be lookups like Final Category.
8. **Tracker signs**: the trackers' `Remark (if any)` holds CREDIT / Debit. Is that how the sign should be read?

## Running the July golden test

Put the stage 2 July files in `~/ENIL-Data/revenue-reco/2026-07/` (see [revenue-stage2.md](revenue-stage2.md)) and
`Book7.xlsx` plus the four trackers in `~/ENIL-Data/revenue-reco/2026-07/stage3/`. Then run
`.venv/bin/pytest recon-core/tests/test_stage3_july_golden.py -v`.
