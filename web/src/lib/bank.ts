import type { Problem, RunState, Upload } from "./api";

export type CategoryTotal = { category: string; lines: number; amount: number };
/** Earlier months' items still open at this month's end (from the open items register). */
export type BroughtForwardSide = {
  lines: number;
  amount: number;
  by_category: CategoryTotal[];
  by_age: { age: string; lines: number; amount: number }[];
  by_month: { month: string; lines: number; amount: number }[];
};
export type Brs = {
  bank_opening: number;
  bank_movement: number;
  bank_closing: number;
  sap_movement: number;
  sap_opening: number | null;
  sap_closing: number | null;
  implied_sap_opening: number;
  implied_sap_closing: number;
  open_sap: CategoryTotal[];
  open_sap_total: number;
  open_bank: CategoryTotal[];
  open_bank_total: number;
  match_differences: number;
  /** Rounding inside earlier months' matched pairs, still in the SAP balance (absent on older runs). */
  earlier_match_differences?: number;
  difference: number | null;
  /** Lines set aside by Finance (by hand or rule): not in this BRS at all. Absent on older runs. */
  set_aside?: { sap: { lines: number; amount: number }; bank: { lines: number; amount: number } };
  /** Absent on runs made before the register. */
  brought_forward?: { sap: BroughtForwardSide; bank: BroughtForwardSide; as_of: string };
};
export type BankCounts = {
  sap_lines: number;
  prior_items: number;
  bank_lines: number;
  /** Earlier bank items cleared in this run (absent on older runs). */
  prior_bank_items?: number;
  /** Earlier months' items still open at this month's end (absent on older runs). */
  bf_sap?: number;
  bf_bank?: number;
  sap_matched: number;
  bank_matched: number;
  sap_open: number;
  bank_open: number;
  matches: number;
  flagged: number;
};
export type BankRunListItem = {
  id: number;
  account: string;
  bank: string;
  month: string; // YYYY-MM
  state: RunState;
  controls_ok: boolean;
  sap_opening_paise: number | null;
  counts: BankCounts;
  brs: Brs;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  prior_run_id: number | null;
  /** This month's open lines that a later month has cleared since. */
  cleared_later?: { lines: number; amount: number };
  /** This month's open lines not cleared by a later month and with no decision yet. */
  needs_look?: number;
};
export type SetAsideRule = {
  name: string;
  field: "date_before" | "gl_account" | "doc_type" | "category" | "amount_at_most";
  value: string;
  side: "sap" | "bank" | "both";
  enabled: boolean;
};
export type BankPattern = { name: string; contains: string[]; category: string; proposed_entry: string };
export type BankSettings = {
  tolerance_paise: number;
  date_window_days: number;
  late_window_days: number;
  reversal_window_days: number;
  group_window_days: number;
  cheque_valid_days: number;
  patterns: BankPattern[];
  set_aside_rules?: SetAsideRule[];
};
export type BankRun = BankRunListItem & {
  summary: {
    counts: BankCounts;
    brs: Brs;
    levels: { level: string; matches: number; lines: number; amount: number }[];
    controls: { name: string; expected: number; actual: number; ok: boolean }[];
  };
  settings: BankSettings;
  problems: Problem[];
  uploads: { sap: Upload; bank: Upload };
  reviews: { needed: number; done: number; missing: string[] };
};
export type BankReview = { decision: string | null; comment: string; by: string | null; at: string } | null;
export type BankLine = {
  id: string;
  side: "sap" | "bank";
  excel_row?: number;
  date: string;
  value_date?: string;
  amount: number;
  doc_no?: string;
  assignment?: string;
  reference?: string;
  check_no?: string;
  text?: string;
  party?: string;
  description?: string;
  doc_type?: string;
  gl_account?: string;
  prior?: boolean;
  carried_from?: string;
  match_id: number | null;
  level: string | null;
  category: string;
  proposed_entry?: string;
  review: BankReview;
  /** For an open line: the later month that cleared it, if any. */
  cleared_in?: { month: string; run_id: number; level: string | null } | null;
};
export type BankMatch = {
  match_no: number;
  level: string;
  reason: string;
  flags: string[];
  gl_amount: number;
  bank_amount: number;
  diff: number;
  manual_by: string | null;
  lines: BankLine[];
  review: BankReview;
};

/** One item of the open items register: a line still open at the end of the month it came from. */
export type RegisterItem = {
  id: number;
  side: "sap" | "bank";
  origin_month: string;
  origin_run_id: number;
  line_id: string;
  date: string;
  amount: number;
  category: string;
  age: string;
  data: BankLine;
  cleared_month: string | null;
  cleared_run_id: number | null;
  cleared_how: { level: string; reason: string; match_no: number } | null;
  decision: string | null;
  comment: string;
  decided_by: string | null;
  decided_at: string | null;
};
type RegisterTotal = { lines: number; amount: number; undecided: number };
export type Register = {
  account: string;
  as_of: string;
  before: string | null;
  status: "open" | "cleared" | "all";
  latest_run: { id: number; month: string; state: RunState } | null;
  accounts: string[];
  totals: { sap: RegisterTotal; bank: RegisterTotal };
  by_age: ({ age: string } & RegisterTotal)[];
  by_month: ({ month: string } & RegisterTotal)[];
  items: RegisterItem[];
};
/** A register item shown with the line components (its data is the original line). */
export const itemLine = (i: RegisterItem): BankLine => ({
  ...i.data, id: `item:${i.id}`, side: i.side, date: i.date, amount: i.amount, category: i.category, match_id: null, level: null,
  review: i.decision || i.comment ? { decision: i.decision, comment: i.comment, by: i.decided_by, at: i.decided_at ?? "" } : null,
});

export const lineRef = (l: BankLine) =>
  l.side === "sap" ? l.assignment || l.reference || l.check_no || "" : l.reference || "";
export const lineText = (l: BankLine) =>
  l.side === "sap" ? [l.party, l.text].filter(Boolean).join(" · ") : l.description || "";
export const monthName = (yyyyMm: string) =>
  new Date(Number(yyyyMm.slice(0, 4)), Number(yyyyMm.slice(5, 7)) - 1, 1).toLocaleString("en-IN", {
    month: "long",
    year: "numeric",
  });

// ---------- bank statement layouts ----------

export type LayoutRole = "date" | "value_date" | "description" | "reference" | "debit" | "credit" | "amount" | "drcr" | "balance" | "branch";
export type LayoutJson = {
  name: string;
  bank: string;
  headers: string[];
  columns: Partial<Record<LayoutRole, string>>;
  amount_style: "separate" | "signed" | "amount_drcr";
  balance_mode: "per_row" | "marker_rows" | "none" | "auto";
  header_rows: number;
  invert_sign: boolean;
};
export type Detection = {
  sheet: string;
  header_row: number;
  header_rows: number;
  headers: string[];
  sample: string[][];
  columns: Partial<Record<LayoutRole, number>>;
  confidence: Partial<Record<LayoutRole, "high" | "low">>;
  roles: Record<LayoutRole, string>;
  file_name: string;
};
export type LayoutPreview = {
  layout: LayoutJson;
  ok: boolean;
  problems: Problem[];
  rows: number;
  month: string;
  credits_paise: number;
  debits_paise: number;
  opening_paise: number;
  closing_paise: number;
  lines: { excel_row: number; date: string; value_date: string; description: string; reference: string; amount: number }[];
};
export type StatementLayoutItem = {
  id: number;
  code: string;
  version: number;
  name: string;
  bank: string;
  active: boolean;
  note: string;
  layout: LayoutJson;
  runs: number;
  created_by: string;
  created_at: string | null;
};
export type LayoutsInfo = { roles: Record<LayoutRole, string>; amount_styles: string[]; items: StatementLayoutItem[] };

export const AMOUNT_STYLE_LABEL: Record<LayoutJson["amount_style"], string> = {
  separate: "Separate debit and credit columns",
  signed: "One amount column (minus = money out)",
  amount_drcr: "Amount column with a Dr / Cr column",
};
export const BALANCE_MODE_LABEL: Record<LayoutJson["balance_mode"], string> = {
  per_row: "Running balance on every row",
  marker_rows: "Opening / closing balance rows",
  none: "No balance (cannot prove completeness)",
  auto: "Worked out from the file",
};
