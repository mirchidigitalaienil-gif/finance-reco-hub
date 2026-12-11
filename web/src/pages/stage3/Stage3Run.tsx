import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColDef } from "ag-grid-community";
import { ArrowRightLeft, Check, CheckCircle2, FileSpreadsheet, FileStack, ListChecks, Scale, Search, Send, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { ControlsCard } from "../../components/Controls";
import { Grid, rupeeCol } from "../../components/Grid";
import { MonthSignOff } from "../../components/MonthSignOff";
import { SignOff } from "../../components/SignOff";
import { useToast } from "../../components/toast";
import {
  Alert,
  AnchorButton,
  Badge,
  Button,
  Card,
  Fold,
  Input,
  NextStep,
  PageHeader,
  PageLoader,
  Pager,
  Stat,
  StateBadge,
  Tabs,
  cn,
  statusTone,
} from "../../components/ui";
import { api, put, query, type Page } from "../../lib/api";
import { dateTime, monthLabel, number, rupees, rupeesShort } from "../../lib/format";
import {
  PROPOSAL_HINT,
  PROPOSAL_LABEL,
  STAGE3_STATUS_HINT,
  STAGE3_STATUSES,
  STAGE3_TONE,
  itemKey,
  type Proposal,
  type Stage3Item,
  type Stage3Run as Run,
} from "../../lib/stage3";
import { Stage3ItemDrawer } from "./Stage3ItemDrawer";

const PAGE_SIZE = 200;
type Direction = "sap" | "tracker" | "all";
const DIRECTIONS: { value: Direction; label: string; hint: string }[] = [
  { value: "sap", label: "SAP → trackers", hint: "Every manual entry posted in SAP, looked up in the trackers" },
  { value: "tracker", label: "Trackers → SAP", hint: "Every tracker entry, looked up in SAP" },
  { value: "all", label: "Both", hint: "All entries from either side" },
];
const chip = (on: boolean) =>
  cn("rounded-full border px-3 py-1 text-xs font-medium", on ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50");

function RecoTab({ run, openFirst }: { run: Run; openFirst: number }) {
  const [direction, setDirection] = useState<Direction>("all");
  const [statuses, setStatuses] = useState<string[]>([]);
  const [needsDecision, setNeedsDecision] = useState(run.pending.items > 0);
  const [unreviewed, setUnreviewed] = useState(false);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Stage3Item | null>(null);
  const reset = () => setPage(1);
  const params = { status: statuses, direction: direction === "all" ? undefined : direction, q: search.trim(),
    needs_decision: needsDecision, unreviewed, page, page_size: PAGE_SIZE };
  const items = useQuery({
    queryKey: ["stage3-items", run.id, params],
    queryFn: () => api<Page<Stage3Item>>(`/api/revenue/stage3/runs/${run.id}/items${query(params)}`),
    placeholderData: keepPreviousData,
  });
  const rows = items.data?.items ?? [];
  const handled = useRef(0);
  useEffect(() => {
    if (!openFirst || handled.current === openFirst || !rows.length) return;
    handled.current = openFirst;
    setOpen(rows.find((r) => r.needs_decision && !r.review?.decision) ?? rows[0]);
  }, [openFirst, rows]);

  const columns = useMemo((): ColDef<Stage3Item>[] => [
    { field: "document_no", headerName: "Document", pinned: "left", width: 120, cellClass: "font-medium", valueFormatter: (p) => p.value || "—" },
    { field: "profit_center", headerName: "Profit Ctr", width: 115 },
    { field: "status", width: 150, cellRenderer: (p: { value: string; data?: Stage3Item }) => (
      <span className="flex h-full items-center gap-1"><Badge tone={STAGE3_TONE[p.value]}>{p.value}</Badge>{p.data?.duplicate && <Badge tone="warn">twice</Badge>}</span>) },
    { field: "sap_paise", headerName: "SAP", ...rupeeCol, width: 140 },
    { field: "tracker_paise", headerName: "Trackers (as typed)", ...rupeeCol, width: 150 },
    { field: "gap_paise", headerName: "Difference", ...rupeeCol, width: 130,
      cellClassRules: { "text-red-700 font-medium": (p) => Math.abs(p.value ?? 0) > run.tolerance_paise } },
    { colId: "lines", headerName: "Lines", width: 80, type: "rightAligned", cellClass: "num",
      valueGetter: (p) => (p.data ? `${p.data.sap_lines ?? 0} / ${p.data.tracker_lines ?? 0}` : "") },
    { colId: "what", headerName: "SAP text / tracker files", flex: 1, minWidth: 180,
      valueGetter: (p) => (p.data ? [p.data.header_text, p.data.files.join(", ")].filter(Boolean).join(" · ") : "") },
    { colId: "review", headerName: "Decision", minWidth: 140,
      cellRenderer: (p: { data?: Stage3Item }) => {
        const review = p.data?.review;
        if (!review?.decision) return p.data?.needs_decision ? <span className="text-xs text-red-600">Decision needed</span> : null;
        return <span className="flex h-full items-center gap-1.5" title={review.comment}><Badge>{review.decision}</Badge><span className="truncate text-slate-600">{review.comment}</span></span>;
      } },
  ], [run.tolerance_paise]);

  const total = items.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const current = open ? (rows.find((r) => itemKey(r) === itemKey(open)) ?? open) : null;
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Every team's tracker, merged, against SAP's manual entries (any Type except D1 / D2), on document number and profit centre. Only tracker
        lines with a GL code starting with 5 are compared; amounts are matched as numbers because the trackers' signs vary, and SAP's sign is used.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs" role="group" aria-label="Direction">
          {DIRECTIONS.map((d) => (
            <button key={d.value} type="button" aria-pressed={direction === d.value} title={d.hint} onClick={() => { setDirection(d.value); reset(); }}
              className={cn("flex items-center gap-1 rounded-md px-2.5 py-1 font-medium", direction === d.value ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900")}>
              {d.value !== "all" && <ArrowRightLeft size={12} aria-hidden />} {d.label}
            </button>
          ))}
        </div>
        <span className="mx-1 hidden h-5 w-px bg-slate-200 sm:block" />
        <button onClick={() => { setNeedsDecision(!needsDecision); reset(); }} className={chip(needsDecision)} aria-pressed={needsDecision}>Needs a decision</button>
        {STAGE3_STATUSES.map((s) => {
          const on = statuses.includes(s);
          return (
            <button key={s} onClick={() => { reset(); setStatuses((c) => (c.includes(s) ? c.filter((x) => x !== s) : [...c, s])); }} aria-pressed={on} title={STAGE3_STATUS_HINT[s]}
              className={cn("num rounded-full px-3 py-1 text-xs ring-1 ring-inset transition-colors",
                on ? cn(statusTone[STAGE3_TONE[s]], "font-medium ring-2") : "text-slate-600 ring-slate-300 hover:bg-slate-50")}>
              {s} · {number(run.statuses[s]?.items ?? 0)}
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <div className="relative w-full sm:w-72">
          <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
          <Input type="search" placeholder="Search document or profit centre" value={search} onChange={(e) => { setSearch(e.target.value); reset(); }} className="pl-9" aria-label="Search" />
        </div>
        <label className="flex items-center gap-1.5 text-slate-700">
          <input type="checkbox" className="accent-brand-600" checked={unreviewed} onChange={(e) => { setUnreviewed(e.target.checked); reset(); }} /> Not yet decided
        </label>
        <span className="ml-auto flex items-center gap-3">
          <span className="num text-xs text-slate-500">{number(total)} items {items.isFetching && "· updating…"}</span>
          <Pager page={page} pages={pages} onPage={setPage} />
        </span>
      </div>
      <Grid rows={rows} columns={columns} onRowClick={setOpen} getRowId={itemKey} emptyText={needsDecision ? "Nothing here needs a decision" : "No items match these filters"} />
      {current && <Stage3ItemDrawer runId={run.id} runState={run.state} tolerance={run.tolerance_paise} item={current} items={rows} onNavigate={setOpen} onClose={() => setOpen(null)} />}
    </div>
  );
}

function AdjustmentsTab({ run }: { run: Run }) {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const proposals = useQuery({ queryKey: ["stage3-proposals", run.id], queryFn: () => api<Proposal[]>(`/api/revenue/stage3/runs/${run.id}/proposals`) });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: string | null }) =>
      put<{ run: Run }>(`/api/revenue/stage3/runs/${run.id}/proposals/${encodeURIComponent(id)}`, { decision, comment: "" }),
    onSuccess: (res, v) => {
      client.setQueryData(["stage3-run", run.id], res.run);
      client.invalidateQueries({ queryKey: ["stage3-proposals", run.id] });
      client.invalidateQueries({ queryKey: ["stage3-runs"] });
      toast(v.decision ? `Adjustment ${v.decision.toLowerCase()}; final file rebuilt` : "Decision cleared");
    },
  });
  const editable = run.state === "draft" && (can(user, "maker") || can(user, "checker"));
  if (proposals.isLoading) return <PageLoader />;
  const list = proposals.data ?? [];
  if (!list.length) return <p className="rounded-md bg-slate-50 px-3 py-6 text-center text-sm text-slate-500">No adjustments: billing already equals SAP on every station.</p>;
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        What the Hub proposes so the final file equals SAP on every station. Accept or reject each; the final file and the station tie-out are rebuilt
        straight away. Until decided, a proposal is applied.
      </p>
      {decide.error && <Alert level="error">{decide.error.message}</Alert>}
      <ul className="space-y-2">
        {list.map((p) => (
          <li key={p.id} className="rounded-lg border border-slate-200 p-3">
            <div className="flex flex-wrap items-start gap-3">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">{PROPOSAL_LABEL[p.kind] ?? p.kind}</span>
                  <Badge tone="neutral">{p.order_key || p.document_no} · {p.profit_center}</Badge>
                  {p.decision ? <Badge tone={p.decision === "Accepted" ? "good" : "bad"}>{p.decision}</Badge> : <Badge tone="warn">Decision needed</Badge>}
                </div>
                <p className="text-sm text-slate-700">{p.reason}</p>
                <p className="text-xs text-slate-500">{PROPOSAL_HINT[p.kind]}</p>
                {p.decided_by && <p className="text-xs text-slate-500">{p.decision} by {p.decided_by} on {dateTime(p.decided_at)}</p>}
              </div>
              <div className="num text-right">
                <div className={cn("text-sm font-semibold", p.amount_paise < 0 && "text-red-700")}>{rupees(p.amount_paise)}</div>
                <div className="text-xs text-slate-500">{number(p.rows)} billing row{p.rows === 1 ? "" : "s"}</div>
              </div>
            </div>
            {editable && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant={p.decision === "Accepted" ? "primary" : "secondary"} loading={decide.isPending && decide.variables?.id === p.id && decide.variables.decision === "Accepted"}
                  onClick={() => decide.mutate({ id: p.id, decision: p.decision === "Accepted" ? null : "Accepted" })}><Check size={14} /> Accept</Button>
                <Button size="sm" variant={p.decision === "Rejected" ? "primary" : "secondary"} loading={decide.isPending && decide.variables?.id === p.id && decide.variables.decision === "Rejected"}
                  onClick={() => decide.mutate({ id: p.id, decision: p.decision === "Rejected" ? null : "Rejected" })}><X size={14} /> Reject</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function TieoutTab({ run }: { run: Run }) {
  const rows = run.summary.final.tieout;
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.filter((r) => r.status !== "Ties");
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        The final file's revenue per station (frequency) against SAP's revenue for {run.period}, system postings and manual entries together. Every
        station should tie within the rounding limit; what is left is listed here.
      </p>
      <label className="flex items-center gap-1.5 text-sm text-slate-700"><input type="checkbox" className="accent-brand-600" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show all {number(rows.length)} stations</label>
      {shown.length === 0 ? (
        <Alert level="ok">Every station ties to SAP within {rupees(run.tolerance_paise)}.</Alert>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="num w-full min-w-[620px] text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr><th className="px-3 py-2 font-medium">Frequency</th><th className="px-3 py-2 font-medium">Station</th><th className="px-3 py-2 text-right font-medium">Final file</th><th className="px-3 py-2 text-right font-medium">SAP</th><th className="px-3 py-2 text-right font-medium">Difference</th><th className="px-3 py-2 font-medium">Status</th></tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.frequency} className="border-t border-slate-100">
                  <td className="px-3 py-1.5 font-medium">{r.frequency || "(no profit centre)"}</td>
                  <td className="px-3 py-1.5">{r.name}</td>
                  <td className="px-3 py-1.5 text-right">{rupees(r.final_paise)}</td>
                  <td className="px-3 py-1.5 text-right">{rupees(r.sap_paise)}</td>
                  <td className={cn("px-3 py-1.5 text-right", r.status !== "Ties" && "font-medium text-red-700")}>{rupees(r.diff_paise)}</td>
                  <td className="px-3 py-1.5"><Badge tone={r.status === "Ties" ? "good" : "warn"}>{r.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function FilesTab({ run }: { run: Run }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Every line of these files (both legs of each entry) is merged into one sheet in Finance's template: download it with
        “Manual entries (merged)”; it is also a sheet of the final revenue file.
      </p>
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="num w-full min-w-[640px] text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr><th className="px-3 py-2 font-medium">Tracker</th><th className="px-3 py-2 font-medium">Sheet used</th><th className="px-3 py-2 text-right font-medium">Revenue lines (GL 5)</th><th className="px-3 py-2 text-right font-medium">Other lines</th><th className="px-3 py-2 text-right font-medium">Skipped</th><th className="px-3 py-2 text-right font-medium">Revenue total (as typed)</th></tr>
          </thead>
          <tbody>
            {run.totals.files.map((f) => (
              <tr key={f.file_name} className="border-t border-slate-100">
                <td className="max-w-[280px] truncate px-3 py-1.5 font-medium" title={f.file_name}>{f.file_name}</td>
                <td className="px-3 py-1.5">{f.sheet}</td>
                <td className="px-3 py-1.5 text-right">{number(f.revenue_lines)}</td>
                <td className="px-3 py-1.5 text-right">{number(f.other_lines)}</td>
                <td className="px-3 py-1.5 text-right">{number(f.skipped)}</td>
                <td className="px-3 py-1.5 text-right">{rupees(f.revenue_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Blocks({ run }: { run: Run }) {
  const f = run.summary.final;
  const order = ["Billing", "Manual entry", "Reversal"];
  const label: Record<string, string> = { Billing: "Billing rows (Final EMSIS, trued up to SAP)", "Manual entry": "Manual entry rows (one per SAP manual line)", Reversal: "Reversal rows (station reclass)" };
  return (
    <div className="space-y-2 px-4 py-3">
      <table className="num w-full text-sm">
        <tbody>
          {order.filter((b) => f.blocks[b]).map((b) => (
            <tr key={b} className="border-t border-slate-100 first:border-0">
              <td className="py-2 pr-3">{label[b]}</td>
              <td className="py-2 pr-3 text-right text-xs text-slate-500">{number(f.blocks[b].rows)} rows</td>
              <td className="py-2 text-right whitespace-nowrap">{rupees(f.blocks[b].revenue_paise)}</td>
            </tr>
          ))}
          <tr className="border-t border-slate-200 font-semibold"><td className="py-2">Final revenue</td><td className="py-2 pr-3 text-right text-xs text-slate-500">Sl.No. {number(f.start_serial)}–{number(f.end_serial)}</td><td className="py-2 text-right">{rupees(f.total_paise)}</td></tr>
          <tr><td className="py-1 text-slate-600">SAP revenue for {run.period} (all types)</td><td /><td className="py-1 text-right text-slate-600">{rupees(run.sap_total_paise)}</td></tr>
        </tbody>
      </table>
    </div>
  );
}

const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function RunNextStep({ run, onReview, onAdjustments }: { run: Run; onReview: () => void; onAdjustments: () => void }) {
  const user = useUser();
  const p = run.pending;
  if (run.state === "approved") return <NextStep tone="done" title="Approved and locked">Approved by {run.approved_by} on {dateTime(run.approved_at)}. Download the final revenue file.</NextStep>;
  if (run.state === "submitted")
    return can(user, "checker") ? (
      <NextStep tone="todo" title="Waiting for your approval" action={<Button onClick={() => scrollTo("signoff")}><CheckCircle2 size={16} /> Check and approve</Button>}>
        Submitted by {run.submitted_by}. Look through the decisions and the adjustments, then approve or send it back with a comment.
      </NextStep>
    ) : <NextStep tone="wait" title="Waiting for the checker">Submitted by {run.submitted_by} on {dateTime(run.submitted_at)}.</NextStep>;
  if (!can(user, "maker") && !can(user, "checker")) return <NextStep tone="wait" title="Being prepared">A maker is preparing this reconciliation.</NextStep>;
  if (p.proposals > 0)
    return (
      <NextStep tone="todo" title={`${number(p.proposals)} adjustment${p.proposals === 1 ? "" : "s"} to accept or reject`} action={<Button onClick={onAdjustments}><ListChecks size={16} /> Review adjustments</Button>}>
        The Hub proposes how the final file is made to equal SAP on every station: foreign-currency true-ups, Brand Placement rows SAP did not book, and station reclasses.
      </NextStep>
    );
  if (p.items > 0)
    return (
      <NextStep tone="todo" title={`${number(p.items)} manual entr${p.items === 1 ? "y needs" : "ies need"} your decision`} action={<Button onClick={onReview}><ListChecks size={16} /> Review first difference</Button>}>
        The trackers and SAP disagree on these documents (amount, profit centre or document number), or an entry is on one side only.
      </NextStep>
    );
  if (!run.controls_ok) return <NextStep tone="todo" title="Control checks do not tie">A total or line count does not add up, so this run cannot be submitted.</NextStep>;
  return can(user, "maker") ? (
    <NextStep tone="done" title="Ready to submit for approval" action={<Button onClick={() => scrollTo("signoff")}><Send size={16} /> Submit</Button>}>Every difference and adjustment has a decision and the control checks tie.</NextStep>
  ) : <NextStep tone="wait" title="Ready for the maker to submit">Every difference and adjustment has a decision.</NextStep>;
}

type TabValue = "reco" | "adjustments" | "tieout" | "files";

export function Stage3RunPage() {
  const id = Number(useParams().id);
  const client = useQueryClient();
  const [tab, setTab] = useState<TabValue>("reco");
  const [openFirst, setOpenFirst] = useState(0);
  const run = useQuery({ queryKey: ["stage3-run", id], queryFn: () => api<Run>(`/api/revenue/stage3/runs/${id}`) });
  if (run.isLoading) return <PageLoader />;
  if (!run.data)
    return (
      <div className="space-y-5">
        <PageHeader title="Stage 3 reconciliation not found" crumbs={[{ label: "Stage 3", to: "/revenue/stage3" }, { label: `Run #${id}` }]} />
        <Alert level="error">{run.error?.message ?? "Run not found"}</Alert>
      </div>
    );
  const r = run.data;
  const month = monthLabel(r.month);
  const t = r.totals;
  const diff = r.final_total_paise - r.sap_total_paise;
  const decided = r.pending.items_needed - r.pending.items + (r.pending.proposals_total - r.pending.proposals);
  const needed = r.pending.items_needed + r.pending.proposals_total;
  const allControls = [...r.summary.controls, ...r.summary.final.controls];

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 3", to: "/revenue/stage3" }, { label: month }]}
        title={month}
        tabTitle={`Revenue reco stage 3 ${month}`}
        badge={<StateBadge state={r.state} />}
        description={<>Manual entries on <Link to={`/revenue/stage2/runs/${r.stage2_run_id}`} className="text-brand-700 hover:underline">stage 2 run #{r.stage2_run_id}</Link> · SAP period {r.period} · {number(t.trackers.files)} tracker{t.trackers.files === 1 ? "" : "s"} · rounding limit {rupees(r.tolerance_paise)} · run #{r.id}</>}
        actions={
          <>
            <AnchorButton href={`/api/revenue/stage3/runs/${r.id}/manual-entries`} title="Every tracker's lines merged into one sheet, in Finance's template (Sr. No. … Commercial type ID)">
              <FileStack size={16} /> Manual entries (merged)
            </AnchorButton>
            <AnchorButton href={`/api/revenue/stage3/runs/${r.id}/final-file`} title="Finance's final revenue file (Book7 layout plus Remarks … Manual Entry Tracker), with the merged manual entries, the adjustments, the manual entry reco, the station tie-out and notes">
              <FileSpreadsheet size={16} /> Final revenue file
            </AnchorButton>
          </>
        }
      />
      {r.stage2_state !== "approved" && r.state !== "approved" && (
        <Alert level="warning">Stage 2 run #{r.stage2_run_id} is not approved yet ({r.stage2_state === "submitted" ? "awaiting approval" : "draft"}); its figures may still change.</Alert>
      )}
      {[...r.summary.problems, ...r.summary.final.problems].map((p, i) => <Alert key={i} level={p.level}>{p.message}</Alert>)}
      <RunNextStep run={r} onReview={() => { setTab("reco"); setOpenFirst((n) => n + 1); }} onAdjustments={() => setTab("adjustments")} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="SAP manual entries" value={number(t.sap_manual.lines)} sub={`${number(t.sap_manual.paired)} paired with a tracker line`}
          hint="SAP lines of the period with any Type except D1 / D2 (Finance's rule)." />
        <Stat label="Tracker revenue lines" value={number(t.trackers.revenue_lines)} sub={`${number(t.trackers.files)} files · ${number(t.trackers.paired)} paired`}
          hint="Lines with a GL code starting with 5, from every tracker uploaded." />
        <Stat label="Final revenue" value={rupeesShort(r.final_total_paise)} sub={`${rupees(diff)} vs SAP · ${number(r.residuals)} station${r.residuals === 1 ? "" : "s"} left`}
          tone={r.residuals ? "warn" : "good"} hint="The final file's Revenue total. Each station should equal SAP's revenue (system postings + manual entries)." />
        <Stat label="Decisions made" value={`${number(decided)} / ${number(needed)}`} sub={r.pending.items + r.pending.proposals ? `${number(r.pending.items + r.pending.proposals)} still to decide` : "all decided"}
          tone={r.pending.items + r.pending.proposals ? "warn" : "good"} progress={{ value: decided, max: needed }}
          hint="Manual entry differences above the rounding limit, and every proposed adjustment." />
      </div>

      <Card>
        <Tabs label="Work on this run" value={tab} onChange={setTab}
          tabs={[
            { value: "reco" as TabValue, label: "Manual entry reco", count: r.pending.items, attention: true },
            { value: "adjustments" as TabValue, label: "Adjustments", count: r.pending.proposals, attention: true },
            { value: "tieout" as TabValue, label: "Station tie-out", count: r.residuals },
            { value: "files" as TabValue, label: "Files", count: t.trackers.files },
          ]} />
        <div className="p-4">
          {tab === "reco" ? <RecoTab run={r} openFirst={openFirst} /> : tab === "adjustments" ? <AdjustmentsTab run={r} /> : tab === "tieout" ? <TieoutTab run={r} /> : <FilesTab run={r} />}
        </div>
      </Card>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <Fold icon={<Scale size={18} />} title="The final revenue file" description="Billing → manual entries → reversals = SAP, per station" defaultOpen>
            <Blocks run={r} />
          </Fold>
          <ControlsCard controls={allControls} footer={<>Trackers: {t.files.map((f) => f.file_name).join(", ")}</>} />
        </div>
        <div id="signoff" className="scroll-mt-6 lg:sticky lg:top-6">
          {r.close ? <MonthSignOff close={r.close} /> : (
            <SignOff run={r} apiBase={`/api/revenue/stage3/runs/${r.id}`}
              onChanged={(updated) => { client.setQueryData(["stage3-run", r.id], updated); client.invalidateQueries({ queryKey: ["stage3-runs"] }); }}
              checks={[
                { label: "Control totals tie", ok: r.controls_ok },
                { label: r.pending.items ? `${number(r.pending.items)} manual entry differences need a decision` : "Every manual entry difference has a decision", ok: r.pending.items === 0 },
                { label: r.pending.proposals ? `${number(r.pending.proposals)} adjustments to accept or reject` : "Every adjustment is decided", ok: r.pending.proposals === 0 },
              ]} />
          )}
        </div>
      </div>
    </div>
  );
}
