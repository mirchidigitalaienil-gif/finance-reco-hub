import { api } from "./api";

/** Bank / SAP vs CMS reconciliation. Every successful run is saved on the server and can be reopened. */
export type Mode = "bank" | "sap";

export type Defaults = {
  bank_dc_map: Record<string, string>;
  cms_dc_map: Record<string, string>;
  sap_pk_map: Record<string, string>;
  location_aliases: Record<string, string>;
  cms_amount_mode: string;
  cms_amount_modes: string[];
  date_order: string;
  sap_sheets: string[];
  auto_alias: boolean;
  tolerance: number;
};

/** The Mapping Rules as edited on screen (maps are "RAW=VALUE" lines). Kept in this browser only. */
export type Rules = {
  bankFlags: string;
  cmsFlags: string;
  sapKeys: string;
  aliases: string;
  amountMode: string;
  dateOrder: "auto" | "DMY" | "MDY";
  sapSheets: string;
  autoAlias: boolean;
};

export type Row = Record<string, string | number | boolean | null>;
export type Line = Row & { match_key: string };

export type RecoResult = {
  mode: Mode;
  left_label: string;
  config: { cms_amount_mode: string; date_order: string; auto_alias: boolean | null };
  counts: { left_rows: number; cms_rows: number; groups: number; period_groups: number };
  warnings: string[];
  summary_columns: string[];
  summary: Row[];
  period: Row[];
  diagnostics: { Section: string; Item: string; Detail: string }[];
  left_lines: Line[];
  cms_lines: Line[];
  xlsx_name: string;
  run_id: number;
  created_at: string;
  /** Present when the run is reopened from the saved list. */
  created_by?: string;
  date_from?: string | null;
  date_to?: string | null;
  cms_files?: SavedFile[];
  other_files?: SavedFile[];
};

export type SavedFile = { name: string; size: number; sha256: string };

/** One row of the saved runs list. */
export type CmsRunItem = {
  id: number;
  mode: Mode;
  left_label: string;
  date_from: string | null;
  date_to: string | null;
  counts: RecoResult["counts"] & { by_status: Record<string, number> };
  warnings: string[];
  cms_files: SavedFile[];
  other_files: SavedFile[];
  created_at: string;
  created_by: string;
};

const STORAGE = "cmsreco.rules.v1";

export const toLines = (map: Record<string, string>) => Object.entries(map).map(([k, v]) => `${k}=${v}`).join("\n");

export function parseLines(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const at = line.indexOf("=");
    if (at < 1) continue;
    const key = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim();
    if (key && value) out[key] = value;
  }
  return out;
}

export function defaultRules(d: Defaults): Rules {
  return {
    bankFlags: toLines(d.bank_dc_map),
    cmsFlags: toLines(d.cms_dc_map),
    sapKeys: toLines(d.sap_pk_map),
    aliases: toLines(d.location_aliases),
    amountMode: d.cms_amount_mode,
    dateOrder: d.date_order as Rules["dateOrder"],
    sapSheets: d.sap_sheets.join(", "),
    autoAlias: d.auto_alias,
  };
}

export function loadRules(d: Defaults): Rules {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE) ?? "null");
    if (saved && typeof saved === "object") return { ...defaultRules(d), ...saved };
  } catch {
    /* ignore a damaged entry */
  }
  return defaultRules(d);
}

export const saveRules = (r: Rules) => localStorage.setItem(STORAGE, JSON.stringify(r));
export const clearRules = () => localStorage.removeItem(STORAGE);

export function settingsPayload(r: Rules) {
  return {
    bank_dc_map: parseLines(r.bankFlags),
    cms_dc_map: parseLines(r.cmsFlags),
    sap_pk_map: parseLines(r.sapKeys),
    location_aliases: parseLines(r.aliases),
    cms_amount_mode: r.amountMode,
    date_order: r.dateOrder,
    sap_sheets: r.sapSheets.split(",").map((s) => s.trim()).filter(Boolean),
    auto_alias: r.autoAlias,
  };
}

export const fetchDefaults = () => api<Defaults>("/api/cms-reco/defaults");

export function runReco(mode: Mode, cms: File[], other: File[], rules: Rules) {
  const form = new FormData();
  form.append("mode", mode);
  form.append("settings", JSON.stringify(settingsPayload(rules)));
  cms.forEach((f) => form.append("cms_files", f, f.name));
  other.forEach((f) => form.append("other_files", f, f.name));
  return api<RecoResult>("/api/cms-reco/run", { method: "POST", body: form });
}

export const fetchRuns = () => api<CmsRunItem[]>("/api/cms-reco/runs");
export const fetchRun = (id: number) => api<RecoResult>(`/api/cms-reco/runs/${id}`);

/** The saved run's Excel report, straight from the server. */
export function downloadReport(result: Pick<RecoResult, "run_id">) {
  const a = document.createElement("a");
  a.href = `/api/cms-reco/runs/${result.run_id}/excel`;
  a.click();
}

/** "2 Nov 2026" from an ISO date. */
export const shortDate = (iso: string | null | undefined) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

export const modeLabel = (mode: Mode) => (mode === "bank" ? "CMS vs Bank statement" : "CMS vs SAP GL");

export const money = (n: unknown) =>
  typeof n === "number" ? n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";

export const statusTone = (status: string) =>
  status === "Matched" ? "good" : status === "Amount Mismatch" ? "bad" : status === "CMS Only" ? "info" : "warn";
