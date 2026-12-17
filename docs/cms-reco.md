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

## Nothing is stored
`POST /api/cms-reco/run` writes the uploads into a temporary directory, runs the match and deletes the directory
before it responds. No database table and no upload store is touched, and nothing is added to the audit log. The
Excel report is returned inside the response and saved from the browser. Mapping rules are kept in the browser
(`localStorage`), per person.

## Code
- `recon_core/bank/cms_reco.py` (bank vs CMS) and `sap_reco.py` (SAP vs CMS): the matching, no web code.
- `api/app/services/cms_reco.py`, `api/app/routes/cms_reco.py`: the stateless endpoint.
- `web/src/pages/cmsreco/`, `web/src/lib/cmsReco.ts`: the screen.
- `scripts/test_cms_bank_reco.py`, `scripts/test_cms_sap_reco.py`: command-line dry runs.

Dependencies: `pandas`, `openpyxl`, `xlrd` (declared in `recon-core/pyproject.toml`).
