# Bank reconciliation: SAP bank GL vs bank statement

Code: `recon-core/src/recon_core/bank/` (loaders, engine, brs, excel, settings), API `api/app/routes/bank.py`,
screens `web/src/pages/bank/`.

## Inputs

**SAP bank GL line items** (the "GL DUMP" export). Required columns: `Document Number`, `G/L Account`,
`Posting Date`, `Amount in Local Currency`, `Assignment`. **`Entry Date` is the matching date**: every date
window, group, reversal window, age and the week a line belongs to use it. Posting Date is kept and shown. A
dump without Entry Date is matched on Posting Date, with a warning. Also read when present: `Reference`,
`Check Number From`, `Document Header Text`, `Text`, `Document Type`, `Posting Key`, `G/L Acct Long Text`,
`Offsetting Account`, `Clearing Document`. The grand-total row at the bottom is checked against the lines.
HDFC has two accounts: **2330, the collection account**, and **2340, the payment account**, which 2330 funds
with an evening sweep (2340 opens and closes at 0 every day). For A/c 2340 the dump covers GLs 34201511
(sweep in from 2330), 34201512 (payments) and 34201901 (salary); 34201510 holds the 31 March cut-over
entries and April's sweeps. The 2330 collection account has its own GLs and has not been reconciled yet.

**Bank statement, any bank** (Excel, CSV, or the HTML that some banks save as `.xls`). Each bank's export
format is a **statement layout** (`recon-core/src/recon_core/bank/layouts.py`, stored in `statement_layouts`):

- **Recognised:** a file whose header row matches a saved layout is read with it automatically.
  HDFC is built in: `Book Date`, `Description`, `Ledger Balance`, `Credit`, `Debit`, `Value Date`,
  `Reference No`, `Transaction Branch`, with daily Opening/Closing Balance rows and a Total row.
- **New layout:** the Hub finds the header row and guesses each column (`bank/detect.py`). It knows names such
  as Txn Date / Narration / Withdrawal / Deposit / Dr-Cr / Balance, and checks the values underneath.
  A maker confirms or fixes the guesses on screen and saves once. Saving is audited, every change is a new
  version, and each run keeps a snapshot of the layout it used. Admins rename or retire layouts under
  Matching settings.
- **Amounts:** separate debit and credit columns, one signed column, or an amount plus a Dr/Cr column. The
  Hub also reads `1,23,456.00 Cr`, `(1,234.00)`, `₹` and `-`. Dates are day first.
- **Self-checks (the safety net):**
  - **Running balance:** the amounts must reproduce it row by row. Newest-first files are turned around.
    This catches debit and credit swapped, a wrong sign, and missing rows.
  - **Balance rows:** where a statement has opening/closing balance rows, they must tie.
  - **Total row:** must equal the lines.
  - **Failure:** the layout cannot be saved and the run cannot start. A statement without a balance column
    gets a warning, because completeness cannot be proved.
- **Skipped rows:** notes, legends and repeated page headings are left out, and narrations wrapped onto a
  second row are joined.
- **Doc-number matching works for every bank** wherever the bank prints the SAP document number in the
  narration.

## Weekly runs

Bank reco is run **once a week**. Each run has its own BRS, review, submit and approval; open items carry
from week to week through the register (the register's "month" fields hold the run's period key: the
week's last day, `YYYY-MM-DD`; older monthly runs keep `YYYY-MM`).

- **Period:** from the day after the account's last run to the last date in the files (SAP by Entry Date,
  the bank by book date). The first run starts at the first date in the files. More than 7 days is a warning.
- **Files:** each week's SAP export (by Entry Date) and statement should hold only that week.
- **Recheck:** a line dated before the week starts is looked up in the earlier weeks by its content (SAP:
  document, G/L, amount, posting and entry date, assignment, text; bank: dates, amount, narration,
  reference). Found: a duplicate, left out (a warning gives the count). Not found: a **mismatch**. So are a
  stored bank line of a day the new statement repeats that the statement no longer shows, and a
  statement whose opening balance (after duplicates) is not the last week's closing balance.
- **Mismatches** stop the run (nothing is saved). The screen lists them and offers **Reset matches from**
  the first mismatch's date: the draft weeks ending on or after it are taken out and their files are re-run
  together with the new ones in one run, so every match from that day on is worked out again. Decisions
  on open items are kept; match reviews in those weeks are not. Submitted or approved weeks cannot be
  reset. The reset and the new run are in the audit log.
- **Replace or delete one file:** on the latest draft week, the SAP file or the bank statement can be
  replaced (or deleted) on its own; the other side's files stay. The week is matched again (it gets a
  new run id; old links follow). Lines that are the same as before, by content, keep their manual
  matches, match reviews, decisions, set-aside and carry-forward marks. The new file goes through the
  same recheck against earlier weeks; a difference offers the same reset. Earlier weeks never change.
- **Carried lines:** earlier weeks' open items show as lines of each later week ("Carried from week
  to ..."), on both sides, until cleared. They can be decided, and matched by hand, right there.
- **Carry forward by hand:** a maker can tick this week's open lines mid-week and carry them to next
  week. They need no decision this week but stay in this week's BRS (they are still outstanding); next
  week they show as carried lines and need a decision there. Undo is possible while the week is a draft.
- **Search:** one box on the run page searches SAP and bank lines together (open, matched and carried):
  cheque or document number, reference, narration, party or bank name, branch, or an amount.
- Monthly runs are still possible through the API (`weekly: false`) and old monthly runs keep working.

## Matching order (strongest evidence first; ambiguous candidates are never auto-matched)

| Level | Rule |
| --- | --- |
| L1 Document number | SAP document number appears in the bank narration (e.g. `4060005231-04 08 2026-HDFCECUR6`), same amount |
| L2 Reference | Assignment / Reference / cheque number / header text = bank Reference No (or a token in the narration), same amount, no date limit. All-digit values compare without leading zeros: SAP cheque `054825` = HDFC `54825` |
| L2 Reference (partial) | A long SAP reference sits inside the bank reference or narration |
| L2 Same narration | SAP's text is the bank narration (an entry booked from the statement, e.g. a rejected salary credit "REV: <account> TO <account>"), same amount, within 3 days |
| SAP reversal pair | Payment and its reversal inside SAP (opposite amounts, linked by assignment, document or clearing document). Knock-offs with no clearing document and a name in Assignment are linked by Document Header Text (the UTR), else by the same text and offsetting account within a month (flagged); the same document type and date win when a reference repeats. When SAP cleared a payment against its reversal but the bank did pay it, the clearing document decides: the SAP pair cancels and the bank line shows as "Paid by the bank, but the SAP payment was reversed" until it meets the payment SAP booked again |
| Bank reversal pair | Bank debit and its refund within the reversal window, sharing a reference |
| L2 Reference (rounding / late) | Reference match where SAP is rounded (within tolerance, default Rs 1) or up to 7 days apart; flagged |
| L4 Group by reference | Several lines on one side with the same reference add up to one line (GST 18 = 9 + 9) |
| L4 Group by date + text | SAP lines posted together add up to one bank line (bulk salary transfer) |
| L3 Amount + date | Same amount within 3 days, one candidate each way |
| L4 Group by date + document type | SAP lines of one date, document type and GL (month-end salary, ES) = 1-3 bank debits up to 10 days later, often next month; fewer bank lines than SAP lines |
| L3 Cheque by amount | A bank "Chq Paid" line and a SAP payment of the same amount dated up to the cheque validity (90 days) + late window earlier, when SAP has no cheque number or the same one; flagged |
| L3 Bank line booked later | The bank paid or received first and Finance booked it in SAP days later (same month or next): same amount, SAP up to the late window after the bank, one candidate each way; flagged |
| Stale cheque written back | SAP's write-back (text "STALE", e.g. `JUL'26#CHQ#54793#4060001252`) cancels the original payment: found by its document number, then cheque number, then a single same-amount payment (flagged) |
| Manual | A maker matched lines by hand with a reason (sums must agree within tolerance) |

## Open items and the BRS

Unmatched SAP lines: cheque issued not yet presented, cheque older than 3 months (stale: write back),
payment not yet debited, receipt not yet credited, stale-cheque write-back, rounding write-off, earlier
month's open item. A cheque's age is counted from its SAP date to the month's last line. Unmatched bank lines are classified by editable patterns
(charges and GST on charges, interest, cheque paid, sweep, return/refund) with a proposed SAP entry; the
Hub never posts.

```
Balance as per SAP = balance as per bank + SAP lines not in the bank - bank lines not in SAP + rounding in matched pairs
                      (this month's and every earlier month's: rounding stays in the SAP balance until written off)
```

With the SAP opening balance entered, the difference must be exactly 0.

**Open items register.** Each month's run keeps only its own SAP and bank lines. A line still open at
the month's end goes into the account's register (`bank_open_items`); every later run tries the open
register items with its own lines, and the ones it clears are stored with that run's matches. An
earlier item is part of month M's BRS ("brought forward from earlier months", with its age) while it
came from before M and nothing up to M has cleared it, so an approved month never changes. A decision
is made once on the item and stays with it in every month until it clears.

- Months are built in order: a run for a month that is not after the account's latest month is refused.
- A manual match or unmatch in an earlier draft month updates the register and the BRS of later draft
  months at once; a line a later month already cleared must be unmatched there first.
- The register page matches items of different months by hand; they clear in the latest draft month.
- **Re-run from this month** re-creates this and the later draft months in order with the same files and
  opening balances (and the current settings), keeping decisions and match reviews: lines are
  recognised again by `side:<file SHA-256 prefix>:<row>`. **Delete draft** works on the latest month.
- A few SAP lines dated in another month (e.g. 31 March cut-over postings in an April dump, at most 10
  lines or 1%) are a warning, not an error.

**Set aside.** Finance can take open lines out of the reconciliation and its BRS completely: by hand
(tick lines on a run or in the register, give a reason; earlier items leave from the latest draft month on)
or by rules in Matching settings (dated before, why it is open, G/L account, document type, amount at
most; e.g. the 31 March cut-over entries and stale cheque write-backs). Set-aside lines need no decision,
are not carried, are listed under "Set aside" and can be brought back (a line brought back is never taken
by a rule again). They stay in the SAP and bank balances, so with the SAP opening entered the BRS
difference includes them until SAP is corrected; the BRS says so. Everything is audited.

## Review and sign-off

Every open item and every flagged match needs a decision (Accepted / Needs fix) before submit; many
items can get one decision at once (e.g. every salary line paid next month: "Accept the lines a later month
cleared" notes the month that cleared each), audited as one entry listing the items; the SAP
opening balance must be entered; controls must tie. A different person approves. Manual matches,
unmatches, opening balance changes and reviews are all in the append-only audit log.

## August 2026 reference result (golden test, HDFC A/c 2340; the files are named "2330")

1,914 SAP lines and 1,182 bank lines. Matched: L1 1,049 · L2 68 (+1 partial) · SAP reversal pairs 215 ·
bank reversal 1 · rounding/late 4 · group by reference 2 · salary groups 2 (Rs 6,96,86,909 and Rs 15,64,778)
· amount + date 51. Open: 6 SAP lines (3 payments not yet debited Rs 23,663.55, 2 stale-cheque write-backs
Rs 5,348.22, rounding Rs 0.31) and 2 bank lines (cheques 54825 and 54827, Rs 31,875, issued in an earlier
month). With SAP opening Rs 0 the BRS difference is Rs 0.00.

## HDFC A/c 2340, April to September 2026

A zero-balance payment account: the statement opens and closes at 0 every month (EOD sweep). The August
files are named "2330" but hold 2340's statement: the evening sweeps come in from the 2330 collection account. Runs #19-#24 in the dev database, built in month order
through the open items register; all controls tie.

| Month | SAP / bank lines | Own open (SAP + bank) | Brought forward (SAP + bank) | Earlier items cleared |
| --- | --- | --- | --- | --- |
| April | 2,116 / 1,174 | 459 + 7 (mostly April salary, paid 5 May) | 0 | 0 |
| May | 2,272 / 1,397 | 344 + 14 (mostly May salary, paid 5 June) | 37 + 7 | 422 |
| June | 1,664 / 1,285 | 35 + 6 | 67 + 21 | 314 |
| July | 1,659 / 1,334 | 9 + 7 | 93 + 27 | 9 |
| August | 1,914 / 1,182 | 4 + 0 | 98 + 34 | 4 |
| September | 1,951 / 1,293 | 11 + 6 | 100 + 34 | 2 |

Before these rules July left 1,063 SAP lines open: cheques never matched by number (leading zero), and
month-end salary paid next month could not be grouped. Two July stale write-backs close April cheques
94 and 100 days old. The "2330" August files belong to 2340 (sweeps come in from 2330; cheque and document
numbers run on), so August is part of the chain. Salary is normally paid the day it is booked; April's and
May's were paid on 5 May and 5/9 June (the first months after the S/4 go-live). With the register, each month shows only its own open lines (August: 4
SAP lines) and the older items once, brought forward (August: 98 SAP and 34 bank); the BRS figures are
the same as when every run carried everything.

## To confirm with Finance

SAP opening balance of the three GLs for 1 Aug · the July BRS open items · rounding tolerance (Rs 1) ·
whether 34201511/512/901 are the complete GL list for A/c 2340 · the 2330 collection account's statement and GLs · their current BRS layout · keeping a
reference in Assignment instead of a user name (5 lines in August had none). For A/c 2340: GL 34201510
(cut-over postings of 31 March, ±Rs 17.6 Cr), the June "BS" lines on 34201512 (Rs 54.2 lakh), salary
timing, the stale write-back GL, the outstanding cheques before April (an opening list), and the August
2340 files.
