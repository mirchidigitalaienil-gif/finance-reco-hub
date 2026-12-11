import type { RunClose } from "./close";
import type { Problem, RunState, Upload } from "./api";

/** Revenue reco stage 2: Final EMSIS vs SAP revenue dump, both ways, on Frequency, Vertical and Parent IO, plus the
 * document check (manual entries). Runs made before the PTOC upload also had Location; each run lists its own params. */
export const PARAMS = ["frequency", "vertical", "io"] as const;
export type Param = "location" | (typeof PARAMS)[number];
export type ViewParam = Param | "order";

export const PARAM_LABEL: Record<ViewParam, string> = {
  location: "Location",
  frequency: "Frequency",
  vertical: "Vertical",
  io: "Parent IO",
  order: "By order",
};

export const PARAM_HINT: Record<ViewParam, string> = {
  location: "City, from the profit centre's 2nd to 5th characters (earlier runs only; it is the same as Frequency).",
  frequency: "Station, from the profit centre's first 6 characters, e.g. P290220300 → P29022 (Finance's Freq Name).",
  vertical: "Vertical (Finance's Category), from the 6th and 7th digits after the “P”, e.g. P290220300 → 03 MAE.",
  io: "Orders rolled up to their Parent IO (child IO types through the month's PTOC report, any other order as it is), SAP Order against EMSIS Internal Order. Only rows with an IO on either side.",
  order: "Each RO / Agreement, from SAP's Document Header Text (EMSIS + RO or Agreement ID). Explains where a difference sits; no decisions here.",
};
export const IO_FLAG_HINT: Record<string, string> = {
  "Child IO not in PTOC": "A child IO type that this month's PTOC does not list, so it could not be rolled up; it is compared as its own IO.",
  "In PTOC under another Parent IO": "Not a child IO type by the rule, but PTOC lists it under another Parent IO. Check whether the child IO types need updating.",
  "Not in the Parent IO master": "Not in the Parent IO list this earlier run used.",
};

export const STAGE2_STATUSES = ["Difference", "Only in EMSIS", "Only in SAP", "Rounding", "Matched"] as const;
export const STAGE2_STATUS_HINT: Record<string, string> = {
  Difference: "Both systems have it, but the amounts differ by more than the rounding limit. Needs a decision.",
  "Only in EMSIS": "Billed in EMSIS, not found in SAP for this period. Needs a decision when above the rounding limit.",
  "Only in SAP": "Posted in SAP, not in the Final EMSIS. Needs a decision when above the rounding limit.",
  Rounding: "A small difference within the rounding limit; no decision needed.",
  Matched: "EMSIS and SAP agree exactly.",
};
export const STAGE2_TONE: Record<string, string> = {
  Difference: "Amount difference",
  "Only in EMSIS": "Only in EMSIS",
  "Only in SAP": "Only in OBR",
  Rounding: "Rounding",
  Matched: "Matched",
};

type Count = { lines: number; revenue_paise: number };
export type Stage2Totals = {
  emsis: { rows: number; net_paise: number };
  sap_file: { lines: number; amount_paise: number };
  sap_period: Count & { amount_paise: number };
  sap_system: Count;
  sap_manual: Count & { amount_paise: number; entries: number };
  difference_paise: number;
  invalid_pc: { sap_lines: number; emsis_rows: number };
};
export type StatusCounts = Record<string, { items: number; gap_paise: number; needs_decision: number }>;

export type Stage2RunListItem = {
  id: number;
  month: string; // YYYYMM
  period: string; // SAP fiscal period, e.g. 2026/04
  state: RunState;
  controls_ok: boolean;
  tolerance_paise: number;
  stage1_run_id: number;
  stage1_state: RunState | null;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  totals: Stage2Totals;
  statuses: Record<Param, StatusCounts>;
  decisions_needed: number;
  pending_decisions: number;
  masters_version: number;
  /** The parameters this run compares, in tab order. */
  params: Param[];
};

export type ManualEntry = {
  document_no: string;
  profit_center: string;
  lines: number;
  amount_paise: number;
  revenue_paise: number;
  header_text: string;
  text: string;
  user_name: string;
  posting_date: string;
  location: string;
  frequency: string;
  vertical: string;
};

export type Stage2Run = Stage2RunListItem & {
  summary: {
    controls: { name: string; expected: number; actual: number; ok: boolean }[];
    problems: Problem[];
    other_periods: Record<string, { lines: number; amount_paise: number }>;
    manual_entries: ManualEntry[];
    files: {
      emsis: { file_name: string; sha256: string };
      sap: { file_name: string; sha256: string };
      ptoc?: { file_name: string; sha256: string; children: number; parents: number };
    };
    logic?: { version: number; params: Param[]; io_source: "ptoc" | "masters" };
    stage1: { run_id: number; state: RunState };
    masters: { id: number; version: number; counts: Record<string, number>; manual_types: string[]; manual_rule_text?: string;
      child_io_suffixes?: string[]; child_io_types?: string[] };
    item_counts: Record<ViewParam, number>;
  };
  uploads: { sap: Upload; ptoc: Upload | null };
  pending_by_param: Record<Param, number>;
  close?: RunClose;
};

export type Stage2Review = { decision: string | null; comment: string; by: string | null; at: string } | null;
export type Stage2Item = {
  param: ViewParam;
  code: string;
  name: string;
  emsis_rows: number | null;
  emsis_paise: number | null;
  sap_rows: number | null;
  sap_paise: number | null;
  gap_paise: number;
  status: string;
  unmapped: boolean;
  needs_decision: boolean;
  review: Stage2Review;
};

export type Stage2Line = {
  line_id: string;
  side: "emsis" | "sap";
  manual: boolean;
  location: string;
  frequency: string;
  vertical: string;
  io: string;
  order_key: string;
  amount_paise: number;
  excel_row: number;
  // EMSIS
  key?: string;
  agency?: string;
  advertiser?: string;
  deal_group?: string;
  channel_name?: string;
  internal_order?: string;
  /** Why the order's Parent IO needs a look ("" when fine). */
  io_flag?: string;
  // SAP
  doc_type?: string;
  document_no?: string;
  header_text?: string;
  text?: string;
  order?: string;
  user_name?: string;
  posting_date?: string;
  profit_center?: string;
  /** SAP line's amount exactly as in the dump (revenue negative). */
  sap_amount_paise?: number;
};
export type OrderBreakdown = { order_key: string; emsis_rows: number; emsis_paise: number; sap_rows: number; sap_paise: number; gap_paise: number };
export type Stage2ItemDetail = Stage2Item & {
  orders: OrderBreakdown[];
  emsis: { total: number; items: Stage2Line[] };
  sap: { total: number; items: Stage2Line[] };
  manual: { total: number; amount_paise: number; items: Stage2Line[] };
};

export type Masters = {
  verticals: Record<string, string>;
  frequencies: Record<string, string>;
  locations: Record<string, string>;
  io_parents: Record<string, string>; // earlier runs only
  manual_types: string[]; // earlier runs only
  system_types: string[];
  child_io_suffixes: string[];
  child_io_types: string[];
  // The final revenue file's MIS columns (stage 3)
  station_attrs: Record<string, { sl_no: string; classification: string; top: string }>;
  sales_team_stations: Record<string, string>;
  final_categories: Record<string, string>;
  final_category_overrides: Record<string, string>;
  other_adjustment_keywords: string[];
};
export type MastersVersion = {
  id: number;
  version: number;
  note: string;
  counts: Record<string, number>;
  created_by: string | null;
  created_at: string | null;
};
export type MastersInfo = { active: MastersVersion & { masters: Masters }; history: MastersVersion[] };

export const codeLabel = (code: string, name: string) => (code ? (name ? `${code} · ${name}` : code) : name);
export const target = (param: string, code: string) => `${param}:${code}`;
