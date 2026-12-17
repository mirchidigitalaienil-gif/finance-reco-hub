import type { RunClose } from "./close";
import type { Problem, RunState, Upload } from "./api";

/** Revenue reco stage 3: Finance's manual entry trackers vs SAP's manual entries, and the final revenue file. */
export const STAGE3_STATUSES = [
  "Amount difference",
  "Document differs",
  "PC differs",
  "Only in SAP",
  "Only in trackers",
  "Sign reversed",
  "Matched",
] as const;

export const STAGE3_STATUS_HINT: Record<string, string> = {
  "Amount difference": "The tracker and SAP amounts for this document and profit centre do not agree. Needs a decision.",
  "Document differs": "The tracker has these lines under another document number (matched on PC, GL and amount). Needs a decision.",
  "PC differs": "The tracker has this line under another profit centre; SAP's is used in the final file. Needs a decision.",
  "Only in SAP": "Posted in SAP by hand, but in no tracker (e.g. a station reclass or a provision). Needs a decision.",
  "Only in trackers": "In a tracker, but not posted in SAP for this period. Needs a decision when above the rounding limit.",
  "Sign reversed": "Same amount, opposite sign in the tracker. The trackers' signs are not consistent, so SAP's is used.",
  Matched: "The tracker and SAP agree on document, profit centre and amount.",
};

export const STAGE3_TONE: Record<string, string> = {
  "Amount difference": "Amount difference",
  "Document differs": "warn",
  "PC differs": "warn",
  "Only in SAP": "Only in EMSIS",
  "Only in trackers": "Only in OBR",
  "Sign reversed": "info",
  Matched: "Matched",
};

export const PROPOSAL_LABEL: Record<string, string> = {
  other_adjustment: "Revenue = SAP (foreign currency)",
  zero_rows: "Not booked in SAP: revenue 0",
  reverse_rows: "Station reclass: reverse billing rows",
};
export const PROPOSAL_HINT: Record<string, string> = {
  other_adjustment: "The order is billed in foreign currency and SAP booked a slightly different rupee amount; the gap goes to Other Adjustment so revenue equals SAP.",
  zero_rows: "Brand Placement rows (Net Amount taken from ER Net) that SAP never booked as revenue; their revenue comes through manual entries, so these rows carry revenue 0.",
  reverse_rows: "A manual SAP entry takes revenue off a station (e.g. the Orange FM reclass). The station's billing rows are copied with revenue negated so the station equals SAP; rows that make up the difference are kept. Rejected: shown as one manual row instead.",
};

export type Stage3Totals = {
  sap_manual: { lines: number; amount_paise: number; paired: number };
  trackers: { files: number; lines: number; revenue_lines: number; revenue_paise: number; paired: number };
  files: { file_name: string; sheet: string; rows: number; revenue_lines: number; other_lines: number; skipped: number; revenue_paise: number; upload_id?: number }[];
};
export type StatusCounts = Record<string, { items: number; sap_paise: number; tracker_paise: number; needs_decision: number }>;
export type Blocks = Record<string, { rows: number; revenue_paise: number }>;
export type Pending = { items: number; items_needed: number; proposals: number; proposals_total: number };
export type Control = { name: string; expected: number; actual: number; ok: boolean };
export type TieoutRow = { frequency: string; name: string; final_paise: number; sap_paise: number; diff_paise: number; status: string };

export type Stage3RunListItem = {
  id: number;
  month: string;
  period: string;
  state: RunState;
  controls_ok: boolean;
  tolerance_paise: number;
  stage2_run_id: number;
  stage2_state: RunState | null;
  stage1_run_id: number | null;
  start_serial: number;
  end_serial: number;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  totals: Stage3Totals;
  statuses: StatusCounts;
  final_total_paise: number;
  sap_total_paise: number;
  blocks: Blocks;
  residuals: number;
  pending: Pending;
};

export type Stage3Run = Stage3RunListItem & {
  summary: {
    controls: Control[];
    problems: Problem[];
    final: { blocks: Blocks; total_paise: number; start_serial: number; end_serial: number; controls: Control[]; problems: Problem[];
      tieout: TieoutRow[]; residuals: number };
  };
  uploads: Upload[];
  close?: RunClose;
};

export type Stage3Review = { decision: string | null; comment: string; by: string | null; at: string } | null;
export type Stage3Item = {
  document_no: string;
  profit_center: string;
  status: string;
  sap_lines: number | null;
  sap_paise: number | null;
  tracker_lines: number | null;
  tracker_paise: number | null;
  gap_paise: number;
  needs_decision: boolean;
  duplicate: boolean;
  files: string[];
  tracker_pcs: string[];
  tracker_docs: string[];
  doc_type: string | null;
  header_text: string | null;
  text: string | null;
  review: Stage3Review;
};
export type Stage3Line = {
  line_id: string;
  paired_with: string | null;
  amount_paise: number;
  excel_row: number;
  document_no: string;
  profit_center: string;
  pair_level?: number | null;
  // SAP
  doc_type?: string;
  account?: string;
  header_text?: string;
  text?: string;
  user_name?: string;
  posting_date?: string;
  sign_reversed?: boolean | null;
  // tracker
  file_name?: string;
  gl_code?: string;
  entry_type?: string;
  release_order?: string;
  client?: string;
  internal_order?: string;
  comm_type?: string;
  remark?: string;
  duplicate?: boolean;
};
export type Stage3ItemDetail = Stage3Item & { sap: Stage3Line[]; tracker: Stage3Line[] };

export type Proposal = {
  id: string;
  kind: string;
  station: string;
  order_key: string;
  document_no: string;
  profit_center: string;
  amount_paise: number;
  rows: number;
  reason: string;
  decision: "Accepted" | "Rejected" | null;
  comment: string;
  decided_by: string | null;
  decided_at: string | null;
};

export const PAIR_LEVEL: Record<number, string> = {
  1: "document + PC + GL + amount",
  2: "document + PC + amount",
  3: "document + amount (other PC)",
  4: "PC + GL + amount (other document)",
};
export const itemKey = (i: { document_no: string; profit_center: string }) => `${i.document_no}|${i.profit_center}`;
