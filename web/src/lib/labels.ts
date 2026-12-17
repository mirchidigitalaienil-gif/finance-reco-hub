/**
 * Plain-language labels for what the engine calls things. The API and the database keep the engine's
 * names (filters and the audit log use them); screens show these instead, with the detail as a hint.
 */

type Label = { label: string; hint: string };

export const BANK_LEVEL: Record<string, Label> = {
  "L1 Document number": {
    label: "Same SAP document number",
    hint: "The SAP document number appears in the bank narration and the amount is the same. Finance's first rule.",
  },
  "L2 Reference": {
    label: "Same reference / UTR",
    hint: "SAP Assignment, Reference or cheque number equals the bank reference (UTR, cheque no.), same amount. No date limit, so a cheque presented months later still matches.",
  },
  "L2 Same narration": {
    label: "Same narration",
    hint: "SAP's text is the bank narration (an entry booked from the statement, such as a rejected salary credit), same amount, within 3 days.",
  },
  "L2 Reference (partial)": {
    label: "Reference inside the narration",
    hint: "A long SAP reference is found inside the bank reference or narration, same amount.",
  },
  "SAP reversal pair": {
    label: "Payment and its reversal in SAP",
    hint: "A payment and its reversal inside SAP cancel each other out; neither reaches the bank.",
  },
  "Bank reversal pair": {
    label: "Bank debit and its refund",
    hint: "The bank debited and refunded the same amount within a few days, sharing a reference.",
  },
  "L2 Reference (rounding / late)": {
    label: "Same reference, small gap",
    hint: "Reference matches but SAP is rounded (up to the tolerance) or the dates are up to 7 days apart. Flagged for a check.",
  },
  "L4 Group by reference": {
    label: "Several lines, one reference",
    hint: "Several lines on one side with the same reference add up to one line on the other (e.g. CGST 9 + SGST 9 = 18).",
  },
  "L4 Group by date + text": {
    label: "Bulk payment (e.g. salary)",
    hint: "SAP lines posted together on one date with the same text add up to one bank line.",
  },
  "L3 Amount + date": {
    label: "Same amount, close date",
    hint: "No reference to go on: same amount within 3 days, and only one possible line on each side.",
  },
  "L4 Group by date + document type": {
    label: "Batch paid later (e.g. month-end salary)",
    hint: "SAP lines of one date and document type add up to 1–3 bank debits a few days later, often in the next month.",
  },
  "L3 Cheque by amount": {
    label: "Cheque, same amount",
    hint: "The bank paid a cheque whose number SAP does not carry; same amount, issued within the cheque's validity. Flagged for a check.",
  },
  "L3 Bank line booked later": {
    label: "Bank line booked in SAP later",
    hint: "A bank line from an earlier month (charge, interest, receipt) and the SAP entry made for it later: same amount, within the late window. Flagged for a check.",
  },
  "Stale cheque written back": {
    label: "Stale cheque written back",
    hint: "SAP's stale-cheque write-back cancels the original cheque payment (found by its document or cheque number). No bank movement.",
  },
  Manual: { label: "Matched by hand", hint: "A maker matched these lines by hand and gave a reason." },
  "Set aside": { label: "Set aside", hint: "Taken out of the reconciliation and its BRS by Finance, by hand or by a rule in Matching settings." },
};

export const levelLabel = (level: string) => BANK_LEVEL[level]?.label ?? level;
export const levelHint = (level: string) => BANK_LEVEL[level]?.hint ?? "";

/** Revenue key statuses keep Finance's own names; this explains each one. */
export const STATUS_HINT: Record<string, string> = {
  "Amount difference": "OBR and EMSIS amounts differ by more than the rounding limit. Needs a decision.",
  "Duration difference": "Amounts agree but the duration (seconds) differs. Needs a decision.",
  "Only in OBR": "Booked in OBR but not billed in EMSIS for this month.",
  "Only in EMSIS": "Billed in EMSIS but not found in OBR for this month.",
  Rounding: "A small difference within the rounding limit; no decision needed.",
  Matched: "OBR and EMSIS agree exactly.",
};

export const TERMS = {
  key: "A key is one Release Order + Agreement ID (e.g. 2994&0). All OBR and EMSIS rows with that key are added up and compared.",
  excluded: "Rows left out on both sides by the exclusion rules (e.g. Gaana, deferred revenue), listed so nothing disappears silently.",
  missingId: "Rows with neither a Release Order nor an Agreement ID cannot be matched, so they are listed separately.",
  flagged: "Matches the Hub made with a small rounding difference or a date gap. Confirm each one.",
  openItem: "A line found on only one side: in SAP but not yet in the bank, or in the bank but not yet in SAP.",
  controls: "Built-in checks that file totals, counted rows and matched amounts all add up, so nothing is lost or double counted.",
};
