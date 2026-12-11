import type { RunClose } from "./close";

export type Problem = { level: "error" | "warning"; message: string };

export type Role = "maker" | "checker" | "admin" | "superadmin";
export type User = { id: number; username: string; display_name: string; role: Role; must_change_password?: boolean };
/** An account as admins see it on the Users screen. */
export type Account = User & { active: boolean; must_change_password: boolean; last_sign_in: string | null };

export type UploadLayout = { id: number; code: string; name: string; bank: string; version: number };
export type Upload = {
  id: number;
  source: "obr" | "emsis" | "sap_gl" | "bank_statement" | "hdfc" | "sap_revenue" | "stage2_working" | "ptoc";
  label: string;
  file_name: string;
  sha256: string;
  rows: number;
  month: string | null;
  net_paise: number;
  duration_x100: number;
  problems: Problem[];
  ok: boolean;
  /** Bank statement in a layout the Hub has not seen: a maker maps its columns once. */
  needs_layout?: boolean;
  layout?: UploadLayout | null;
  uploaded_at: string | null;
};

export type Totals = { rows: number; net_paise: number; duration_x100: number };
export type SideTotals = {
  /** Present on runs made with Finance's value rules (Brand Placement, duration by rate type). */
  as_exported?: Totals;
  adjustments?: {
    brand_placement: { rows: number; net_paise: number };
    duration_not_counted: { rows: number; duration_x100: number };
  };
  file: Totals;
  included: Totals;
  excluded: Totals;
  missing_id: Totals;
  excluded_by_rule: Record<string, { rows: number; net_paise: number }>;
};
export type StatusSummary = { keys: number; obr_paise: number; emsis_paise: number; gap_paise: number };
export type Control = { name: string; expected: number; actual: number; ok: boolean };
export type RuleDef = { name: string; field: string; operator: string; values: string[]; enabled: boolean };

export type RunState = "draft" | "submitted" | "approved";
export type RunListItem = {
  id: number;
  month: string;
  state: RunState;
  controls_ok: boolean;
  tolerance_paise: number;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  statuses: Record<string, StatusSummary>;
  included: { obr: Totals; emsis: Totals };
};
export type Run = RunListItem & {
  summary: {
    sides: { obr: SideTotals; emsis: SideTotals };
    statuses: Record<string, StatusSummary>;
    controls: Control[];
    problems: Problem[];
    rules: RuleDef[];
    /** Absent on runs made before Finance's value rules. */
    logic?: { version: number; brand_placement: boolean; duration_rate_types: string[] | null };
  };
  uploads: { obr: Upload; emsis: Upload };
  reviewed_keys: number;
  /** Amount/duration differences without a review decision; must be 0 to submit. */
  pending_decisions: number;
  /** The month's revenue close, when it has one: the run is signed off with the month. */
  close?: RunClose;
};

export type Review = { decision: string | null; comment: string; by: string | null; at: string } | null;
export type KeyRow = {
  key: string;
  ro: number;
  agr: number;
  obr_rows: number | null;
  obr_paise: number | null;
  obr_duration_x100: number | null;
  emsis_rows: number | null;
  emsis_paise: number | null;
  emsis_duration_x100: number | null;
  gap_paise: number;
  gap_duration_x100: number;
  status: string;
  zero_value: boolean;
  review: Review;
};
export type SourceRow = {
  source: "obr" | "emsis";
  excel_row: number;
  key: string;
  ro: number;
  agr: number;
  net_paise: number;
  duration_x100: number;
  deal_group: string;
  deal_type: string;
  gl_account: string;
  gl_desc: string;
  channel_id: string;
  channel_name: string;
  agency: string;
  advertiser: string;
  currency: string;
  invoice_type: string;
  excluded_rule: string | null;
  missing_id: boolean;
  net_file_paise?: number | null;
  bp_filled?: boolean | null;
  duration_not_counted?: boolean | null;
};
export type KeyDetail = KeyRow & { rows: { obr: SourceRow[]; emsis: SourceRow[] } };
export type Page<T> = { total: number; page: number; page_size: number; items: T[] };
export type RulesInfo = {
  active: { id: number; version: number; rules: RuleDef[]; note: string; created_at: string | null };
  fields: Record<string, string>;
  operators: Record<string, string>;
  history: { id: number; version: number; rules: RuleDef[]; note: string; created_at: string | null }[];
  always_applied: { name: string; text: string }[];
};

export const STATUSES = [
  "Amount difference",
  "Duration difference",
  "Only in OBR",
  "Only in EMSIS",
  "Rounding",
  "Matched",
] as const;

export class ApiError extends Error {
  status: number;
  problems: Problem[];
  /** For a run that was re-run: the run that replaced it. */
  replacedBy?: number;
  /** The full error detail (e.g. a weekly bank run's mismatches and where to reset from). */
  detail?: Record<string, unknown>;
  constructor(status: number, message: string, problems: Problem[] = [], replacedBy?: number, detail?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.problems = problems;
    this.replacedBy = replacedBy;
    this.detail = detail;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  let problems: Problem[] = [];
  let replacedBy: number | undefined;
  let full: Record<string, unknown> | undefined;
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") message = detail;
    else if (detail?.message) {
      message = detail.message;
      problems = detail.problems ?? [];
      replacedBy = detail.replaced_by ?? undefined;
      full = detail;
    } else if (Array.isArray(detail)) message = detail.map((d: { msg: string }) => d.msg).join("; ");
  } catch {
    /* not JSON */
  }
  return new ApiError(res.status, message, problems, replacedBy, full);
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (!res.ok) throw await parseError(res);
  return res.json() as Promise<T>;
}

export const post = <T>(path: string, body: unknown = {}) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body) });
export const put = <T>(path: string, body: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const patch = <T>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export function query(params: Record<string, string | number | boolean | string[] | undefined>): string {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value === undefined || value === "" || value === false) continue;
    if (Array.isArray(value)) value.forEach((v) => search.append(name, v));
    else search.set(name, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const keyPath = (key: string) => encodeURIComponent(key);
