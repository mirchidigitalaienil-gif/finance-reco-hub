# Bank/SAP vs CMS reco

A screen (Home card **Bank/SAP vs CMS reconciliation** (or Bank reco → **Bank/SAP vs CMS reco**)) that compares the CMS folder export with either the cumulative bank
statement or the SAP GL dump.

## What it matches on
Only these four things, nothing else:

| Key | CMS side | Bank side | SAP side |
|---|---|---|---|
| Value date | `value_date` | `Value Date` | `Posting Date` |
| Location | `pickup_location` | `Transaction Branch` | the place in `G/L Acct Long Text` ("HDFC CMS PUNE") |
| Debit/credit flag | `debit_credit_flag` | `Debit / Credit` | `Posting Key` (40 = credit, 50 = debit) |
| Amount | summed per group, within ₹0.01 | summed per group | absolute value, summed per group |

Blank locations become `CORPORATE`. Debit and credit are never netted. Results: Matched, Amount Mismatch,
Bank/SAP Only, CMS Only; one view per date and one over the whole period (cancels batch-timing differences).

## Saved runs
Every successful run is saved, like the other reconciliations:

- A `cms_runs` row: who ran it and when, the mode, the first and last value date, the counts per status, the mapping
  rules used, and the name, size and SHA-256 of every input file.
- A folder `DATA_DIR/cms_runs/<id>-<random>/` with the input files (`inputs/cms`, `inputs/other`), the full result
  (`result.json.gz`) and the Excel report (`report.xlsx`).
- An audit entry (`cms_reco_run`).

A run that fails (unreadable file, bad rules) saves nothing. Screens: the home card's **All reconciliations** lists
every run (`/bank/cms/runs`); a run opens at `/bank/cms/runs/<id>` with its files, result and Excel download. Makers
(and admins) run comparisons; every signed-in user can read the saved ones. Mapping rules are still kept in the
browser (`localStorage`), per person; the rules a run used are saved with it.

API: `POST /api/cms-reco/run` (runs and saves; returns the result with `run_id`), `GET /api/cms-reco/runs`,
`GET /api/cms-reco/runs/{id}`, `GET /api/cms-reco/runs/{id}/excel`. Migration `a7c3e51d9b02` adds the table.

## Code
- `recon_core/bank/cms_reco.py` (bank vs CMS) and `sap_reco.py` (SAP vs CMS): the matching, no web code.
- `api/app/services/cms_reco.py`, `api/app/routes/cms_reco.py`: run-and-save, list, open, Excel.
- `web/src/pages/cmsreco/`, `web/src/lib/cmsReco.ts`: the run screen, the saved runs list and a saved run.
- `scripts/test_cms_bank_reco.py`, `scripts/test_cms_sap_reco.py`: command-line dry runs.

Dependencies: `pandas`, `openpyxl`, `xlrd` (declared in `recon-core/pyproject.toml`).
