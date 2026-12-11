# ENIL Finance Automation (Finance Reco Hub)

An on-premise web app that automates reconciliations and schedules for the ENIL
(Entertainment Network India Ltd, the Mirchi brand, Times Group) Finance team.

- Proposal, architecture, roadmap and a "Finance terms explained" tab (Claude Doc):
  https://claude.ai/code/artifact/67ac068a-cbf6-4b15-bc2d-33bb84738259
- Status: two modules built and running locally, each with Excel output, review screens and
  maker/checker sign-off:
  - **Revenue reco stage 1 (OBR vs EMSIS)** reproduces Finance's June 2026 Reco sheet key by key
    (Rs 28.65 Cr), with the Brand Placement and duration rules.
    - It produces the "Final EMSIS" file in Finance's worked layout (columns A to BP, Finance's tabs).
    Spec: [docs/revenue-stage1.md](docs/revenue-stage1.md).
  - **Revenue reco stage 2 (Final EMSIS vs SAP Rev Dump)** checks billing against SAP on Adya's four parameters,
    both ways: Frequency, Vertical, Parent IO and the doc check. Parent IO uses the PTOC report uploaded with each
    month's run. Manual (SS) entries are listed apart; there is a bridge and controls. It outputs a Reco Excel and
    the Rev Dump Final with Finance's yellow columns.
    - July 2026: Parent IO equals hers on all 1,363 orders; 66/74 stations and 165/168 IOs equal her differences.
    - Spec: [docs/revenue-stage2.md](docs/revenue-stage2.md).
  - **Bank reco (SAP bank GL vs bank statement)** matches 1,908 of 1,914 SAP lines and 1,180 of
    1,182 bank lines for August 2026 (HDFC A/c 2340, the payment account); the BRS ties to Rs 0.00. Any bank's Excel/CSV
    statement can be uploaded: a new layout is mapped once on screen, proved against the statement's own
    running balance, then recognised automatically. Each month shows its own open lines; older ones sit in
    one open items register, are tried every month and decided once, so cheques presented late, month-end
    salary paid next month and stale cheques close by themselves (HDFC A/c 2340, April to September 2026).
    Spec: [docs/bank-reco.md](docs/bank-reco.md).
  Next: confirm the stage 2 open points with Adya (the manual entry files for the doc check, Segment Check).
- **On the server:** http://10.158.204.57:8084 (ENIL network only), Docker on the shared Ubuntu server.
  Deploy, accounts, backups and rollback: [docs/deploy.md](docs/deploy.md).

## Run it locally

Prerequisites: Python 3.11, Node 24 + pnpm, PostgreSQL 17 (Homebrew, running).

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e "recon-core[dev]" -e "api[dev]"
cp api/.env.example api/.env   # then set SECRET_KEY and DEV_USER_PASSWORD
createdb reco_hub && createdb reco_hub_test
cd api && ../.venv/bin/alembic upgrade head && ../.venv/bin/python -m app.seed && cd ..
(cd web && pnpm install)
```

Start: API `.venv/bin/uvicorn --app-dir api app.main:app --port 8000 --reload`, web `pnpm --dir web dev`,
then open http://localhost:5173 and sign in as `maker1`, `checker1` or `admin1` (password from `api/.env`).
Both are also defined in `.claude/launch.json`.

Tests: `.venv/bin/pytest recon-core/tests api/tests` (the June golden test runs only when the real
files exist in `~/ENIL-Data/revenue-reco/2026-06/`; the August bank golden test in
`~/ENIL-Data/bank-reco/2026-08/`). Command line without the web app:
`.venv/bin/python -m recon_core.revenue.cli OBR_FILE EMSIS_FILE --out reco.xlsx`.
Synthetic demo files: `.venv/bin/python samples/generate.py`.

Real ENIL files live only in `~/ENIL-Data/` (outside the repo); `.gitignore` blocks spreadsheets
everywhere except `samples/`.

---

## 1. Context

| Item | Detail |
| --- | --- |
| Company | ENIL, listed company. Revenue: radio ad airtime (FCT), plus events, digital and Gaana (non-FCT) |
| Contacts | Chintan Chauhan, Yogesh Rajpal, Om Prakash, Sanjay Ballabh; Adya Thakur (revenue reco) |
| Focus points from Finance | Bank reconciliation, GST reconciliation, expense schedule |
| Second workstream | Revenue reco: OBR vs EMSIS, then EMSIS vs SAP (requested by Adya Thakur), see section 6 |
| ERP | SAP S/4HANA, latest version (exact release and hosting, on-prem vs RISE, to confirm) |
| Banks | HDFC about 80% (including vendor invoice payments), then ICICI and others |
| Hard rule | Everything on ENIL premises. No data leaves ENIL's network: no cloud AI, no CDN, no telemetry |

---

## 2. Modules

| Module | What it does | Phase |
| --- | --- | --- |
| M1 Bank Reco | SAP bank GL vs HDFC statement (ICICI next); BRS; exception queue; manual match | Built (HDFC) |
| M2 GST Reco | Purchase register vs GSTR-2B per GSTIN; vendor follow-up drafts | 1 |
| M3 TB and Expense Schedules | TB to ENIL schedule formats, month-on-month variances | 1 |
| M4 Close Tracker | Month-end checklist with maker/checker sign-off | 1 |
| M5 TDS / 26AS Reco | TDS receivable in books vs Form 26AS / AIS | 2 |
| M6 Invoice Reader | Local OCR + local AI on vendor invoice PDFs | 3 |
| M7 Journal Entry Checks | Weekend postings, round amounts, Benford, outliers | 3 |
| M8 Ask-the-TB | Plain-English questions over finance data, local model | 3 |
| Revenue Reco | Stage 1 OBR vs EMSIS (ZEMSIS119) by RO&AgrID; stage 2 Final EMSIS vs SAP on Frequency, Vertical, Parent IO (PTOC) and doc check | Stages 1 and 2 built |
| HDFC payments | Pre-payment checks, reverse-feed (UTR) matching, payment advice | 2 |

Principle: matching and arithmetic are deterministic rules (auditable). AI only suggests,
only for fuzzy work, only from Phase 3, only on ENIL's own GPU server. Nothing posts to SAP;
people post after maker/checker review.

---

## 3. Roadmap

| Phase | Scope | Gate to move on |
| --- | --- | --- |
| 0 Discovery (weeks 1-2) | Live walkthrough of each process, masked sample files, IT asks | IT approves VM + SAP access route |
| 1 Rules-only pilot (weeks 3-10) | Bank + GST reco, schedules, close tracker on 1 bank account, 1 GSTIN, 2 months of data | Finance signs off match rate and hours saved |
| 2 Rollout (weeks 11-16) | All banks and GSTINs, read-only SAP API, TDS/26AS, HDFC payment checks, handover runbook | GPU + AI security review passed |
| 3 AI + insights (week 17+) | Narration matching, invoice reader, commentary, JE checks, Ask-the-TB | - |

Week numbers are estimates until discovery is done.

---

## 4. Getting data out of SAP

| Option | Use |
| --- | --- |
| File export (CSV/TXT) via a protected layout or nightly background job | Phase 1 pilot: starts immediately, no SAP change |
| Read-only OData APIs (e.g. Journal Entry Item - Read, `API_JOURNALENTRYITEMBASIC_SRV`) | Phase 2: no manual effort, data cannot be edited on the way |
| Custom CDS views exposed as OData | Gaps with no standard API (payment run, imported bank statements) |
| ODBC for ABAP | Bulk SQL-style reads if needed |
| Direct HANA DB access | Not allowed (SAP Note 2511210, licence restrictions) |

Read-only setup the SAP team must provide: technical (system) user, display-only role
(`ACTVT 03`) limited to ENIL company codes and the listed services, HTTPS from one Hub server IP,
security audit log on, test system first. Check SAP Digital Access licensing for the technical user.
GSTR-2B, 26AS and bank statements stay file uploads regardless (they come from portals / banks).

---

## 5. Bank reconciliation design

### Matching ladder (Finance's rule: document number first, then reference)

| Level | Rule | Must also agree |
| --- | --- | --- |
| L1 | SAP document number (company code + BELNR + fiscal year) found in bank Chq./Ref.No. or narration | Amount, direction |
| L2 | SAP reference (XBLNR / ZUONR / cheque no / UTR) = bank Chq./Ref.No. or reference in narration | Amount, direction |
| L3 | Amount + date window (+/-3 days) + party name similarity | Single candidate only |
| L4 | Many-to-one: several SAP lines = one bank credit (agency lump sums, net of TDS) | Same party, nearby dates |
| L5 | Known bank patterns: charges, GST on charges, interest, returns | - |
| L6 | Everything else to the review queue | - |

Mirrors SAP EBS interpretation algorithms 020 (document number search) and 021 (reference
document number search). Every match stores its level and reason; ambiguous candidates are
never auto-matched; "reference matched but amount differs" is always flagged for review.
Doc numbers reach the bank statement only for ENIL's own outgoing payments (if the payment
file to HDFC carries them); agency receipts never carry SAP doc numbers.

### Pipeline

1. Parse each file with a per-format parser (SAP CSV, HDFC Excel, ICICI Excel, MT940) into one common table
2. Validate: required columns by header name, opening + lines = closing, running balance per row, period check, duplicate-file fingerprint
3. Enrich: extract UTR, cheque no, doc no, party name from narration and SAP text (regex + name cleanup)
4. Match through L1-L6
5. Classify leftovers: deposit in transit, cheque not presented, not yet booked (charges, interest), error
6. Build BRS; difference must be exactly zero
7. Maker reviews, checker signs off; everything saved with an audit log; open items carry forward

### Data contract

SAP export columns: company code, fiscal year, document number, line item, posting date,
document date, value date, G/L account, house bank/account ID, amount (local currency),
debit/credit indicator (SHKZG), document type, reference (XBLNR), assignment (ZUONR),
item text (SGTXT), cheque number, business partner, clearing document and date, reversal fields (STBLG).

Bank statement columns: date, value date, narration, Chq./Ref.No., withdrawal, deposit,
closing balance, plus opening/closing balance from header or summary.
HDFC Excel layout: Date | Narration | Chq./Ref.No. | Value Dt | Withdrawal Amt. | Deposit Amt. | Closing Balance.

### Known problems and fixes

| Problem | Fix |
| --- | --- |
| Users change the SAP export layout | Protected layout or scheduled job; reject files missing required columns |
| Excel strips leading zeros from doc numbers | Export CSV/TXT; read all ID columns as text; normalise both sides |
| Excel keeps only 15 digits (long references become 1.23E+17, digits lost) | Never route through Excel; detect and reject scientific notation |
| Trailing minus (58,000-) or lost sign | Use the debit/credit indicator; parser handles trailing minus |
| Number/date formats follow user settings | Fixed technical user for exports; format detection + control totals |
| Totals/subtotal rows in exports | Export without totals; skip rows without a document number |
| Reversed documents appear twice | Pair original and reversal using reversal fields |
| Main bank GL vs incoming/outgoing clearing GLs in S/4HANA | Fixed GL list per bank account (confirm ENIL's setup) |
| Doc numbers repeat per year and company code | Composite key: company code + doc no + fiscal year |
| HDFC narration truncated (~100 chars) | Use Chq./Ref.No. too; prefer MT940 / H2H files |
| Header and summary rows in bank Excel | Find header row by column names |
| Missing statement rows | Running-balance check stops the run |
| Bank format changes | Versioned parser per bank, fails loudly |
| Payment returns, charges + GST lines | Pattern rules; pair returns with originals |

---

## 6. Revenue reco workstream (Adya Thakur)

Monthly check that revenue agrees across bookings, billing and the books. Today Adya does it by
hand in Excel (pivots + lookups); the Hub replaces that.

EMSIS is a third-party billing tool ENIL uses (not an SAP module); its invoices post into SAP.

```
Stage 1:  OBR  <->  EMSIS (ZEMSIS119)   bookings vs billing
                    | once verified, OBR is dropped
Stage 2:  EMSIS <-> SAP (Rev Dump)      did all billing reach SAP correctly?
Stage 3:  manual entry trackers <-> SAP manual entries, then the final revenue file (Book7)
```

The stages chain by month (stage 3 is built on the month's stage 2 run, which is built on stage 1). The
**Revenue close** page runs them as one monthly flow: drop each file as it arrives, every stage runs by itself, and
the month is submitted and approved once. See [docs/revenue-close.md](docs/revenue-close.md).

### Input files (sample month: Jun 2026)

| File | Rows | Net amount | Key columns |
| --- | --- | --- | --- |
| OBR (`.xlsb`, 148 cols) | 17,786 | Rs 34.50 Cr | Release Order, Agr ID, Net Amount, Total Duration, Deal type Group, GL Account Desc, Channel Name, Year Month |
| EMSIS report ZEMSIS119 (`.xlsb`, 101 cols) | 16,266 | Rs 34.50 Cr | Release order, Agr Id, Net Amount, Duration, Deal type Group, GL Description, Playing Channel, Year Month |
| Rev Dump, SAP GL line items (`.xlsx`, 18 cols) | 19,024 (Apr-Jun) | - | Account, Year/Month, Amt in loc.cur., Document Header Text, Text, DocumentNo |

Adya's working file (`ZEMSIS119 report for Jun 2026.xlsb`) shows her method: a Reco sheet
(OBR pivot, EMSIS pivot, lookup, difference) plus one tab per exclusion.

### Stage 1: OBR vs EMSIS (scope agreed, ready to build)

1. **Upload** OBR + ZEMSIS119 for the month.
2. **Validate**: required columns by name, single month in both files, show row count and total
   per file; stop with a clear error on a wrong file or month.
3. **Key** = `RO&AgrID` (Release Order & Agreement ID, blank or 0 becomes `0`):
   `4348&0`, `0&42145`, `946&39703`. Rows with neither go to a **Missing ID** list, never dropped.
4. **Exclude** (same rules on both files, rows kept in an **Excluded** tab with the reason;
   Finance can edit the rule list):

   | Rule | Detected by | June (OBR) |
   | --- | --- | --- |
   | Gaana subscriptions | Deal type Group = `Gaana` (+ zero-value Gaana marketing lines) | Rs 5.38 Cr, 171 rows |
   | Brand licensing (related-party licence fees: ENIL LLC, Mirchi Bahrain, ENIL Inc...) | Deal type Group = `BRAND LICENSING` | Rs 22.9 L, 5 rows |
   | Deferred revenue | GL 24000601 | Rs 35.7 L, 10 rows |
   | International stations | Channel = Bahrain, Doha, New Jersey | Rs 2.3 L, 267 rows |

5. **Compare** per key: sum of Net Amount and Duration on each side.

   | Status | Meaning |
   | --- | --- |
   | Matched | Same amount and duration |
   | Rounding | Amount gap <= Rs 10 (limit to confirm) |
   | Amount difference | Amount gap > Rs 10 |
   | Duration difference | Amount fine, duration differs |
   | Only in OBR | Booked, not billed |
   | Only in EMSIS | Billed, not booked |
   | Zero value | Rs 0 on both sides, kept aside |

6. **Control totals** must tie: each file total = counted + excluded; total gap = sum of key-level gaps.
7. **Output**: review screen (summary, filters, drill-down to source rows, comments, maker/checker
   sign-off) and Excel in Adya's layout: Summary, Reco, Only in OBR / Only in EMSIS, Excluded, Missing ID.

**June reference test** (our output must match her Reco sheet): Rs 28.51 Cr on both sides after
exclusions, total gap Rs 294. 2,261 keys exact, 84 rounding, 2 real gaps (`2994&0` Rs 218.88,
`4748&0` Rs 11.52), 41 only in OBR (all Rs 0).

### Stage 2: Final EMSIS vs SAP (built; see [docs/revenue-stage2.md](docs/revenue-stage2.md))

Adya confirmed the method: the Final EMSIS is validated against the SAP Rev Dump on four parameters, both ways
(EMSIS → SAP and SAP → EMSIS). Location is not one of them; it is the same as Frequency.

| Parameter | EMSIS | SAP |
| --- | --- | --- |
| Frequency (station) | `Profit Center` first 6 characters | `Profit Ctr` first 6 characters |
| Vertical | `Profit Center` 6th–7th digits after `P` | `Profit Ctr` 6th–7th digits after `P` |
| Parent IO | `Internal Order`, rolled up | `Order`, rolled up |
| Doc check | — | Manual entries (any Type except D1 / D2) by document + profit centre; matched with the trackers in stage 3 |

- Profit centre `P290220300`: Frequency `P29022` (Bangalore -2 (95)), Vertical `03` (MAE); holds on all 24,611 July lines.
- Parent IO: the IO type (first 4 digits) ending in 50 or 111, plus 8012 (confirmed), is a child IO.
  - A child IO rolls up through the month's **PTOC upload**; any other order is its own Parent IO.
  - When a child IO has several parents in PTOC, the smallest is used, as in Finance's PTOC pivot.
- SAP period uses an April fiscal year: July 2026 = `2026/04`. Revenue is a credit, so the sign is turned;
  difference = EMSIS − SAP.
- Manual entries (any SAP Type except `D1` / `D2`, Adya's rule; July: all `SS`) are left out of the checks and listed
  by document + profit centre (her Doct_Check).
  Bridge: EMSIS − differences = SAP system postings; + manual entries = SAP total.
- The order key from Document Header Text gives an order-level view that explains each difference:
  - `EMSIS` + 9-digit RO + FY + period (20 chars)
  - `EMSIS` + 9-digit Agr ID + period (16 chars)
  - `MPING` + RO
- July (her file): Parent IO equal on all 1,363 orders; frequency 66/74 stations exact; IO 165/168 exact.
  - The remaining gaps look like prebilling manual entries from her doc check files (Surat's ₹18,135 is exactly
    one), which is open point 2.
  - Delhi's ₹25 L gap is a manual reclass; without it only RO 6801 remains.
- Earlier June trial (by key only): SAP Rs 30.93 Cr = system postings Rs 28.63 Cr + manual JEs Rs 2.30 Cr.

### Stage 3: manual entries and the final revenue file (built; see [docs/revenue-stage3.md](docs/revenue-stage3.md))

- Upload every team's manual entry tracker at once (any sheet name; only GL 5 lines count); they are merged and
  matched with SAP's manual entries on document number + profit centre, both ways.
- The Hub then builds the month's final revenue file in Book7's 72 columns: billing rows (Final EMSIS), one row per
  SAP manual entry, and reversal rows for a station reclass. Foreign-currency true-ups, Brand Placement rows SAP did
  not book, and reclass reversals are proposals the maker accepts or rejects.
- MIS columns (A-Basis, Top 8/27, B-Basis, Final Category…) come from masters imported from an earlier final file.
- July: the final file equals Book7 to the paisa (₹23,06,33,338.03); every station ties to SAP except Delhi
  −₹534.91 (RO 6801, as in Book7).

### Data quirks seen in the samples

- Files are `.xlsb`; IDs come through as numbers (`5171.0`), so normalise to integer text before building keys.
- Excel `#N/A` shows up as `0x2a` in `.xlsb` reads.
- Her manual sheet had 27 hand-added EMSIS rows (Rs 2.60 Cr) with no key that the pivot silently
  dropped; the Hub must flag these instead.
- Her Reco sheet was built on an earlier OBR pull; always record which file version each run used.
- Net Amount is in INR even for foreign-currency rows; credit notes are negative.

### Build order

1. File reader + validation for OBR and ZEMSIS119
2. Stage 1 engine + editable exclusion rules (must reproduce the June reference test)
3. Excel output in Adya's layout
4. Review screen + sign-off
5. Stage 2 EMSIS vs SAP + bridge, with the monthly PTOC upload (built; July golden test passes on the real files)
6. Stage 3 manual entries + final revenue file (built; July output equals Book7)
7. Revenue close: stages 1-3 as one monthly flow with one sign-off (built)
8. Run on a second month to prove the rules hold

### To confirm with Adya

- [ ] Rounding limit (Rs 10?) and whether duration differences are flagged
- [ ] Is the 4-rule exclusion list complete and fixed month to month?
- [ ] Is the Rev Dump the right SAP report for stage 2, and are its 12 GLs the full list?
- [ ] Tolerance for USD exchange-rate gaps
- [ ] Stage 3 open points (reclass reversal rule, zeroing, influencer accrual details, Other Adjustment sign,
      Sl.No.): see [docs/revenue-stage3.md](docs/revenue-stage3.md#open-points-to-confirm-with-adya-built-with-the-default-shown)
- [ ] Stage 2 open points (manual entry files for the doc check, Segment Check / ERCU,
      tolerance): see [docs/revenue-stage2.md](docs/revenue-stage2.md#open-points-to-confirm-with-adya-built-with-the-default-shown)
- [ ] Can OBR and ZEMSIS119 be exported as CSV / fixed layout instead of `.xlsb`?

---

## 7. GST and HDFC payments (summary)

- GST reco: purchase register (SAP) vs GSTR-2B JSON per GSTIN. Buckets: matched; amount mismatch;
  in books not in 2B (chase vendor, ITC at risk); in 2B not in books (missed claim).
  Match on GSTIN + normalised invoice number + taxable value with tolerance.
- HDFC payment flow: SAP payment run (F110) -> payment file to HDFC net banking or H2H ->
  checker authorises in HDFC -> HDFC pays (NEFT/RTGS/IMPS) and returns reverse feed with UTRs ->
  statement -> clearing and bank reco.
- Hub adds: duplicate-invoice and changed-bank-details checks, PAN/GSTIN checks, GST-not-in-2B flag,
  MSME 45-day list, reverse-feed matching, payment advice drafts. The Hub never sends money and opens
  no new link to HDFC.

---

## 8. Architecture and stack (all open source, installed offline)

Three layers: a pure Python matching engine (`recon-core`), a thin API + screens around it, and
minimal infrastructure (PostgreSQL + login + web server). Same engine for the demo and production.

| Layer | Final pick | Licence |
| --- | --- | --- |
| Language | Python 3.12 (engine + API), TypeScript (screens) | - |
| Table processing | Polars (strict types, IDs stay text) + DuckDB (matching passes as SQL) | MIT |
| File reading | fastexcel / calamine (.xlsx, .xlsb, .xls), mt-940 (bank MT940), own parsers per bank/report | MIT / BSD |
| File checks (data contracts) | Pandera schemas: required columns, types, control totals | MIT |
| Fuzzy names | RapidFuzz | MIT |
| Many-to-one matching | Google OR-Tools CP-SAT (agency lump sums, with tolerance and time limit) | Apache 2.0 |
| Editable rules | GoRules ZEN engine decision tables (tolerances, windows, exclusions, charge patterns) | MIT |
| Money | Integer paise / Decimal, never float | - |
| API | FastAPI + Pydantic | MIT |
| Background jobs | Procrastinate (queue inside PostgreSQL, no Redis/Valkey) | MIT |
| Database + audit | PostgreSQL + pgAudit, append-only audit tables, pgBackRest backups | PostgreSQL / MIT |
| Screens | React + Vite + Refine + shadcn/ui + AG Grid Community (all bundled, no CDN) | MIT |
| Excel-like editing (later, if wanted) | Univer (test .xlsx fidelity first) | Apache 2.0 core |
| Excel / PDF output | openpyxl, XlsxWriter, WeasyPrint | MIT / BSD |
| Login | Keycloak federated with ENIL Active Directory (or ENIL's ADFS directly) | Apache 2.0 |
| Deploy | Docker Engine / Podman + Compose, Nginx, offline install bundle; OpenBao or IT vault for secrets | Apache 2.0 / BSD / MPL |
| Monitoring | GlitchTip (errors), Uptime Kuma or Prometheus + Grafana | MIT / Apache 2.0 |
| Local AI (Phase 3) | vLLM with structured outputs (Ollama for testing), Docling + PaddleOCR/Tesseract; Apache-2.0 open-weight model (e.g. gpt-oss-20b or Qwen3) | Apache 2.0 / MIT |
| Testing | pytest, Hypothesis, Faker (synthetic Indian data), Playwright, golden test sets (e.g. June revenue reco) | MIT / Apache 2.0 |
| Demo only | Streamlit screen over the same engine | Apache 2.0 |
| Dashboards (later, only if asked) | Apache Superset | Apache 2.0 |

References only (not used as-is): India Compliance (ERPNext) for GST logic; hanzoai/reconciliation,
easy-reconciler, Blnk for matching ideas; Frappe Framework considered as an alternative app shell.
Avoid: n8n (licence, paid SSO), Metabase (paid row-level security), Vanna (archived), Redis (licence
change), Handsontable (non-commercial licence), low-code builders (paid SSO, weaker audit), Celery
(needs a separate broker).

Hardware: Phase 1 VM 8 vCPU / 32 GB RAM / 500 GB SSD. Phase 3 GPU server with 24-48 GB VRAM
(L4 / A10 / L40S), 64-128 GB RAM.

---

## 9. Security and compliance

- On-premise only; outbound internet blocked for the app
- Read-only SAP access; nothing posts to SAP automatically
- Maker/checker on every output (internal financial controls)
- Append-only audit log of uploads, matches, overrides and approvals (Companies (Accounts) Rules edit-log)
- Access to unpublished results restricted and logged (SEBI insider trading rules, UPSI)
- Personal data minimised (DPDP Act 2023)
- Encryption at rest and in transit; secrets in a vault
- Offline install bundle with pinned versions, scanned by IT
- **Development uses synthetic or masked data only. Never put real ENIL data into any AI tool or outside ENIL's network.**

---

## 10. Open questions

Finance
- [ ] Does the HDFC payment file carry the SAP payment document number, and where does HDFC return it (Ref.No. or narration)?
- [ ] Where do staff type the UTR on manual receipts: Reference, Assignment or item text?
- [ ] Which bank GLs to reconcile: main bank account and/or incoming/outgoing clearing accounts?
- [ ] Exact expense schedule formats (MIS and financial statements)
- [ ] Bank account and GSTIN counts, monthly transaction volume
- [ ] Revenue reco: see the checklist in section 6 (Adya)

SAP / IT
- [ ] S/4HANA release; on-prem or RISE private cloud
- [ ] Is electronic bank statement import used for HDFC/ICICI, which algorithms (020/021), current auto-clear rate?
- [ ] Protected export layout or nightly CSV job possible?
- [ ] Which OData APIs / CDS views can be released to a read-only user; Digital Access licence check
- [ ] Server OS, Docker/Podman allowed, standard database, AD groups, software approval process, backups
- [ ] HDFC file specs (bulk upload, reverse feed, statement / MT940) from the HDFC relationship manager

---

## 11. Next steps

1. Show Adya the stage 1 Excel and screens for June; confirm rounding limit, duration flag, exclusions.
2. Revenue reco stage 2: go through the open points in [docs/revenue-stage2.md](docs/revenue-stage2.md) with Adya
   and get the manual entry files for the doc check.
3. Bank reco: get the SAP opening balance and March BRS open items for A/c 2340, the 2330 collection account's files, Finance's BRS layout,
   and one real ICICI statement (with its SAP GL dump) to confirm the any-bank upload on real data.
4. Get answers to the open questions from Finance (Adya for revenue reco) and IT.

## Folder layout

```
recon-core/     Python library (no web code): reader, normalise, Pandera checks, rules, engines, Excel writer, tests
api/            FastAPI app, PostgreSQL models + Alembic migrations, dev login, append-only audit log, tests
web/            React + Vite + TanStack Query + AG Grid screens (served by the API once built)
samples/        synthetic demo files and their generator (never real data)
docs/           specs and data contracts
deploy/         Docker Compose stack for ENIL's server, deploy and nightly backup scripts (docs/deploy.md)
ai/             later: local AI (Phase 3)
```

Stage 1 choices: inline runs (about 3 s for a month) instead of a job queue; a small JSON rule table
instead of GoRules ZEN; plain React Router instead of Refine. Procrastinate, ZEN and Keycloak come
in with bank reco and deployment.
