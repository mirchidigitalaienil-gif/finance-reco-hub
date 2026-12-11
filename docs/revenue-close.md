# Revenue close: stages 1–3 as one monthly flow

Each month has one page, **Revenue close · Sep 2026** (`/revenue/close/202609`). It takes the month's files as they
arrive, runs each stage by itself as soon as its files are in, and has **one** maker/checker sign-off for all three
stages. The stage pages ([stage 2](revenue-stage2.md), [stage 3](revenue-stage3.md)) are still where the differences
are reviewed in detail.

Code: `api/app/services/revenue_close.py`, `api/app/routes/revenue_close.py`, `web/src/pages/close/`. Table
`revenue_closes` (migration `3f8a2c71d9e4`).

## Files and when each stage runs

| Stage | Files on the page | Runs when |
| --- | --- | --- |
| 1 · OBR vs EMSIS | OBR, EMSIS (ZEMSIS119) | both are in |
| 2 · EMSIS vs SAP | SAP revenue dump, PTOC | stage 1 has run and both files are in |
| 3 · Manual entries and final file | the trackers (any number, added as each person sends theirs) | stage 2 has run, at least one tracker is in, and the first Sl.No. is known |

Checks when a file is dropped:
- **Slot:** the file must be the right kind for its slot.
- **Month:** OBR and EMSIS must be for the page's month.
- **SAP period:** the SAP dump must have lines for the month's fiscal period (July = 2026/04).
- **Errors:** a file with errors is refused, and its problems are shown.
- **Trackers:** the same tracker file can't be added twice.

**Settings:**
- **Rounding limit:** ₹10 by default, used by all three stages.
- **Starting Sl.No.:** blank means "continue after the latest earlier month's final file". For the first month in the Hub, the maker enters it (July 2026: 49,151).

## Re-runs and decisions

**Replacing a file** runs its own stage again, plus every stage after it:
- **EMSIS:** all three stages.
- **SAP dump:** stages 2 and 3.
- **A tracker added or removed:** stage 3 only.

**Settings:**
- A new rounding limit runs all three stages again.
- A new Sl.No. runs only stage 3.

**"Run again"** on a stage card runs that one stage on demand.

**The old run** stays in the history as a draft. The page shows "Runs this month": every run, why it was made, and how many decisions carried over.

**Decisions carry over** to the new run for every item the new run still has:
- stage 1 by key
- stage 2 by parameter + code
- stage 3 by document + profit centre
- stage 3 adjustments by their id (`fx:<order>`, `zero:<order>`, `reclass:<line>`)

The comment ends with "· carried from run #N". The decided adjustments are applied to the new final file straight away.

**If a stage can't run** on the files (e.g. a stage 2 error), the card shows why, and the stages after it wait.

All of a file drop's stage runs are made in one transaction, while the month's row is locked. Two people dropping files
at the same time can't create duplicate runs.

## One sign-off

- **Submit (maker)** needs all of these:
  - the three stages are built on the page's current files and settings
  - each stage's control totals tie
  - every difference is decided in each stage, including the stage 3 adjustments

  Submitting sets the month and its three runs to *submitted*.
- **Approve (checker)** needs a checker who is none of these:
  - the person who started the month
  - the person who submitted it
  - the person who made any of the three runs

  Approving sets the month and its three runs to *approved*, which locks them.
- **Send back (checker, with a reason)**: puts the month and its runs back to draft.
- **On the stage pages:** a run that belongs to a month can't be submitted, approved or sent back on its own. Its sign-off box links to the month instead. If its month replaced it, the box says so.
- **Runs approved before the month page** (July's stage 3 run #1) stay approved. The month's sign-off covers the others.

## Month pack

"Month pack" downloads one zip with these files, from the month's current runs:
- the stage 1 workbook
- the Final ZEMSIS119
- the stage 2 workbook
- the Rev Dump_Final
- the final revenue file
- the merged manual entries

Each file is the same as the download on its stage page. July 2026 takes about 20 seconds.

## Existing months

The migration made a close for every month that already had a stage 3 run. Each one is built on that run's chain (stage 3 → its stage 2 → its stage 1) and its files. It is approved only if all three runs were.

July 2026 came in as a **draft**:
- stage 1 run #11 and stage 2 run #2 were never approved, and they still have 1 and 15 decisions open
- stage 3 run #1 is approved

## Home

Each month that is not yet approved is one task, for example:
- "14 decisions to make (stage 1: 3 · stage 2: 6 · stage 3: 5)"
- "Waiting for: SAP revenue dump, PTOC report"
- "ready to submit the month"
- "approve the month"

The month's stage runs are no longer listed on Home one by one.
