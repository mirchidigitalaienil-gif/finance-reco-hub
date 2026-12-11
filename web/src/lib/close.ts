import type { Problem, RunState, Upload } from "./api";

/** Revenue close: one month's stages 1-3, run as their files arrive, signed off once. */
export type Slot = "obr" | "emsis" | "sap" | "ptoc";
export type StageStatus = "waiting" | "built" | "stale" | "failed";
export type Fact = { label: string; value: number; kind: "money" | "count" };

export type CloseStage = {
  stage: 1 | 2 | 3;
  status: StageStatus;
  waiting_for: string[];
  error: { stage: number; message: string; problems: Problem[] } | null;
  run: {
    id: number;
    state: RunState;
    controls_ok: boolean;
    created_at: string;
    pending: number;
    pending_detail: string;
    facts: Fact[];
  } | null;
};

export type CloseListItem = {
  id: number;
  month: string;
  state: RunState;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  stages: CloseStage[];
  pending: number;
  controls_ok: boolean;
  checks: { label: string; ok: boolean }[];
};

export type Close = CloseListItem & {
  files: Record<Slot, Upload | null> & { trackers: Upload[] };
  settings: { tolerance_paise: number; start_serial: number | null; effective_start_serial: number | null; start_serial_source: string };
  history: { stage: number; old_run: number | null; new_run: number; reason: string; carried: number; by: string | null; at: string }[];
};

/** On a stage run's page: the month it is signed off with. */
export type RunClose = { month: string; state: RunState; current: boolean; current_run_id: number | null } | null;

export const STAGE_INFO = {
  1: { title: "Stage 1 · OBR vs EMSIS", short: "OBR vs EMSIS", href: (id: number) => `/runs/${id}` },
  2: { title: "Stage 2 · EMSIS vs SAP", short: "EMSIS vs SAP", href: (id: number) => `/revenue/stage2/runs/${id}` },
  3: { title: "Stage 3 · Manual entries and final file", short: "Manual entries", href: (id: number) => `/revenue/stage3/runs/${id}` },
} as const;

export const STATUS_LABEL: Record<StageStatus, string> = {
  waiting: "Waiting for files",
  built: "Built",
  stale: "Out of date",
  failed: "Could not run",
};

/** "202609" -> "Sep 2026" */
export const shortMonth = (yyyymm: string) =>
  new Date(Number(yyyymm.slice(0, 4)), Number(yyyymm.slice(4, 6)) - 1, 1).toLocaleString("en-IN", { month: "short", year: "numeric" });
