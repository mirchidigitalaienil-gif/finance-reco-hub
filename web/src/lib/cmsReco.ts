import { api } from "./api";

/** Bank / SAP vs CMS reconciliation. Everything is computed per request: the server stores nothing. */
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
  xlsx_base64: string;
  xlsx_name: string;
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

/** The Excel report arrives inside the response; this saves it from memory without any server round trip. */
export function downloadReport(result: RecoResult) {
  const bytes = Uint8Array.from(atob(result.xlsx_base64), (c) => c.charCodeAt(0));
  const blob = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = result.xlsx_name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const money = (n: unknown) =>
  typeof n === "number" ? n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";

export const statusTone = (status: string) =>
  status === "Matched" ? "good" : status === "Amount Mismatch" ? "bad" : status === "CMS Only" ? "info" : "warn";
