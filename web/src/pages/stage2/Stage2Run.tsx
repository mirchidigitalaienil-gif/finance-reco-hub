import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColDef } from "ag-grid-community";
import { ArrowRightLeft, CheckCircle2, Download, FileSpreadsheet, FileStack, ListChecks, Scale, Search, Send } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { ControlsCard } from "../../components/Controls";
import { Grid, rupeeCol } from "../../components/Grid";
import { MonthSignOff } from "../../components/MonthSignOff";
import { SignOff } from "../../components/SignOff";
import {
  Alert,
  AnchorButton,
  Badge,
  Button,
  Card,
  EmptyState,
  Fold,
  Hint,
  Input,
  LinkButton,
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
import { api, query, type Page } from "../../lib/api";
import { dateTime, monthLabel, number, rupees, rupeesShort } from "../../lib/format";
import {
  PARAM_HINT,
  PARAM_LABEL,
  PARAMS,
  STAGE2_STATUS_HINT,
  STAGE2_STATUSES,
  STAGE2_TONE,
  type Param,
  type Stage2Item,
  type Stage2Run as Run,
  type ViewParam,
} from "../../lib/stage2";
import { Stage2ItemDrawer } from "./Stage2ItemDrawer";

const PAGE_SIZE = 200;
type Direction = "emsis" | "sap" | "all";
const DIRECTIONS: { value: Direction; label: string; hint: string }[] = [
  { value: "emsis", label: "EMSIS → SAP", hint: "Every code billed in EMSIS, looked up in SAP" },
  { value: "sap", label: "SAP → EMSIS", hint: "Every code posted in SAP, looked up in EMSIS" },
  { value: "all", label: "Both", hint: "All codes from either side" },
];

function ParamTab({ run, param, openFirst }: { run: Run; param: ViewParam; openFirst: number }) {
  const decidable = param !== "order";
  const [direction, setDirection] = useState<Direction>("emsis");
  const [statuses, setStatuses] = useState<string[]>([]);
  const [needsDecision, setNeedsDecision] = useState(decidable);
  const [unreviewed, setUnreviewed] = useState(false);
  const [unmapped, setUnmapped] = useState(false);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Stage2Item | null>(null);
  const reset = () => setPage(1);

  const params = {
    param, status: statuses, direction: direction === "all" ? undefined : direction, q: search.trim(),
    needs_decision: needsDecision, unreviewed, unmapped, page, page_size: PAGE_SIZE,
  };
  const items = useQuery({
    queryKey: ["stage2-items", run.id, params],
    queryFn: () => api<Page<Stage2Item>>(`/api/revenue/stage2/runs/${run.id}/items${query(params)}`),
    placeholderData: keepPreviousData,
  });
  const rows = items.data?.items ?? [];

  // "Review first difference" at the top opens the first item that still needs a decision.
  const handled = useRef(0);
  useEffect(() => {
    if (!openFirst || handled.current === openFirst || !rows.length) return;
    handled.current = openFirst;
    setOpen(rows.find((r) => r.needs_decision && !r.review?.decision) ?? rows[0]);
  }, [openFirst, rows]);

  const columns = useMemo(
    (): ColDef<Stage2Item>[] => [
      { field: "code", headerName: param === "order" ? "Order" : "Code", pinned: "left", width: param === "io" ? 130 : 110, cellClass: "font-medium",
        valueFormatter: (p) => p.value || "—" },
      { field: "name", headerName: "Name", flex: 1, minWidth: 140,
        cellRenderer: (p: { value: string; data?: Stage2Item }) => (
          <span className="flex h-full items-center gap-1.5">
            <span className="truncate">{p.value}</span>
            {p.data?.unmapped && <Badge tone="warn">not in masters</Badge>}
          </span>
        ) },
      { field: "status", width: 140, cellRenderer: (p: { value: string }) => <span className="flex h-full items-center"><Badge tone={STAGE2_TONE[p.value]}>{p.value}</Badge></span> },
      { field: "emsis_paise", headerName: "EMSIS", ...rupeeCol, width: 145 },
      { field: "sap_paise", headerName: "SAP", ...rupeeCol, width: 145 },
      { field: "gap_paise", headerName: "Difference", ...rupeeCol, width: 135,
        cellClassRules: { "text-red-700 font-medium": (p) => Math.abs(p.value ?? 0) > run.tolerance_paise } },
      { colId: "rows", headerName: "Rows / lines", width: 100, type: "rightAligned", cellClass: "num",
        valueGetter: (p) => (p.data ? `${p.data.emsis_rows ?? 0} / ${p.data.sap_rows ?? 0}` : "") },
      ...(decidable
        ? [{
            colId: "review", headerName: "Decision", minWidth: 150, flex: 1,
            valueGetter: (p: { data?: Stage2Item }) => p.data?.review?.decision ?? "",
            cellRenderer: (p: { data?: Stage2Item }) => {
              const review = p.data?.review;
              if (!review?.decision)
                return p.data?.needs_decision ? <span className="text-xs text-red-600">Decision needed</span> : null;
              return (
                <span className="flex h-full items-center gap-1.5" title={review.comment}>
                  <Badge>{review.decision}</Badge>
                  <span className="truncate text-slate-600">{review.comment}</span>
                </span>
              );
            },
          } as ColDef<Stage2Item>]
        : []),
    ],
    [param, decidable, run.tolerance_paise],
  );

  const total = items.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const counts = param === "order" ? null : run.statuses[param as Param];
  const current = open ? (rows.find((r) => r.code === open.code) ?? open) : null;
  const toggle = (s: string) => {
    reset();
    setStatuses((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  };
  const chip = (on: boolean) =>
    cn("rounded-full border px-3 py-1 text-xs font-medium", on ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50");

  return (
    <div className="space-y-3">
      <p className="flex items-start gap-1.5 text-sm text-slate-600">{PARAM_HINT[param]}</p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs" role="group" aria-label="Direction">
          {DIRECTIONS.map((d) => (
            <button key={d.value} type="button" aria-pressed={direction === d.value} title={d.hint}
              onClick={() => { setDirection(d.value); reset(); }}
              className={cn("flex items-center gap-1 rounded-md px-2.5 py-1 font-medium",
                direction === d.value ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900")}>
              {d.value !== "all" && <ArrowRightLeft size={12} aria-hidden />} {d.label}
            </button>
          ))}
        </div>
        <span className="mx-1 hidden h-5 w-px bg-slate-200 sm:block" />
        {decidable && (
          <button onClick={() => { setNeedsDecision(!needsDecision); reset(); }} className={chip(needsDecision)} aria-pressed={needsDecision}>
            Needs a decision
          </button>
        )}
        {STAGE2_STATUSES.map((s) => {
          const on = statuses.includes(s);
          return (
            <button key={s} onClick={() => toggle(s)} aria-pressed={on} title={STAGE2_STATUS_HINT[s]}
              className={cn("num rounded-full px-3 py-1 text-xs ring-1 ring-inset transition-colors",
                on ? cn(statusTone[STAGE2_TONE[s]], "font-medium ring-2") : "text-slate-600 ring-slate-300 hover:bg-slate-50")}>
              {s}{counts && ` · ${number(counts[s]?.items ?? 0)}`}
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <div className="relative w-full sm:w-72">
          <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
          <Input type="search" placeholder={param === "order" ? "Search RO or Agreement, e.g. RO 6801" : "Search code or name"}
            value={search} onChange={(e) => { setSearch(e.target.value); reset(); }} className="pl-9" aria-label="Search items" />
        </div>
        {decidable && (
          <label className="flex items-center gap-1.5 text-slate-700">
            <input type="checkbox" className="accent-brand-600" checked={unreviewed} onChange={(e) => { setUnreviewed(e.target.checked); reset(); }} /> Not yet decided
          </label>
        )}
        <label className="flex items-center gap-1.5 text-slate-700">
          <input type="checkbox" className="accent-brand-600" checked={unmapped} onChange={(e) => { setUnmapped(e.target.checked); reset(); }} /> Not in masters
        </label>
        <span className="ml-auto flex items-center gap-3">
          <span className="num text-xs text-slate-500">{number(total)} items {items.isFetching && "· updating…"}</span>
          <Pager page={page} pages={pages} onPage={setPage} />
        </span>
      </div>
      <Grid rows={rows} columns={columns} onRowClick={setOpen} getRowId={(r) => `${r.param}:${r.code}`}
        emptyText={needsDecision ? "Nothing here needs a decision" : "No items match these filters"} />
      <p className="text-xs text-slate-500">Click an item to see both sides' rows, the orders behind the difference, and record a decision.</p>
      {current && (
        <Stage2ItemDrawer runId={run.id} runState={run.state} tolerance={run.tolerance_paise} item={current} items={rows}
          onNavigate={setOpen} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}

function ManualTab({ run }: { run: Run }) {
  const entries = run.summary.manual_entries;
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: ["stage2-manual", run.id],
    queryFn: () => api<{ total: number; items: (Run["summary"]["manual_entries"][number] & { lines_detail: { line_id: string; excel_row: number; sap_amount_paise: number; text?: string; header_text?: string }[] })[] }>(
      `/api/revenue/stage2/runs/${run.id}/manual`),
    enabled: openDoc !== null,
  });
  const t = run.totals.sap_manual;
  const rule = run.summary.masters.manual_rule_text ?? `Type ${run.summary.masters.manual_types.join(", ")}`;
  if (!entries.length) return <EmptyState icon={<CheckCircle2 size={22} />} title="No manual entries">No manual SAP lines ({rule}) in {run.period}.</EmptyState>;
  return (
    <div className="space-y-3">
      <Alert level="info">
        {number(t.lines)} manual SAP lines ({rule}) in {run.period}, {number(t.entries)} entries by document and profit
        centre, SAP amount {rupees(t.amount_paise)}. They are not part of any EMSIS bill, so they are left out of the Frequency, Vertical and Parent IO checks and listed here: the document check (Finance's Doct_Check).
      </Alert>
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full min-w-[820px] text-sm">
          <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500">
            <tr>
              <th className="px-3 py-2 font-medium">DocumentNo</th>
              <th className="px-3 py-2 font-medium">Profit Ctr</th>
              <th className="px-3 py-2 text-right font-medium">Lines</th>
              <th className="px-3 py-2 text-right font-medium">SAP amount</th>
              <th className="px-3 py-2 font-medium">Header text / text</th>
              <th className="px-3 py-2 font-medium">User</th>
              <th className="px-3 py-2 font-medium">Posted</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => {
              const id = `${e.document_no}|${e.profit_center}`;
              const lines = detail.data?.items.find((d) => `${d.document_no}|${d.profit_center}` === id)?.lines_detail;
              return [
                <tr key={id} className="cursor-pointer border-t border-slate-100 align-top hover:bg-slate-50" onClick={() => setOpenDoc(openDoc === id ? null : id)}>
                  <td className="px-3 py-2 font-medium">{e.document_no}</td>
                  <td className="px-3 py-2">{e.profit_center || <span className="text-red-600">blank</span>}</td>
                  <td className="num px-3 py-2 text-right">{number(e.lines)}</td>
                  <td className={cn("num px-3 py-2 text-right whitespace-nowrap", e.amount_paise < 0 && "text-red-700")}>{rupees(e.amount_paise)}</td>
                  <td className="max-w-[320px] px-3 py-2"><div className="truncate" title={e.header_text}>{e.header_text}</div><div className="truncate text-xs text-slate-500" title={e.text}>{e.text}</div></td>
                  <td className="px-3 py-2">{e.user_name}</td>
                  <td className="px-3 py-2 whitespace-nowrap">{e.posting_date}</td>
                </tr>,
                openDoc === id && (
                  <tr key={`${id}-lines`} className="bg-slate-50/70">
                    <td colSpan={7} className="px-3 py-2">
                      {!lines ? <PageLoader /> : (
                        <ul className="num space-y-0.5 text-xs text-slate-600">
                          {lines.map((l) => <li key={l.line_id}>Row {l.excel_row}: {rupees(l.sap_amount_paise)} {l.text && `· ${l.text}`}</li>)}
                        </ul>
                      )}
                    </td>
                  </tr>
                ),
              ];
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Bridge({ run }: { run: Run }) {
  const t = run.totals;
  const rows: [string, number | null, number, boolean?][] = [
    ["Billing in the Final EMSIS (stage 1 counted rows)", t.emsis.rows, t.emsis.net_paise],
    ["Less: differences (EMSIS − SAP system postings)", null, -t.difference_paise],
    ["= SAP system postings (revenue, shown positive)", t.sap_system.lines, t.sap_system.revenue_paise, true],
    ["Add: manual entries (Type SS)", t.sap_manual.lines, t.sap_manual.revenue_paise],
    [`= SAP revenue for ${run.period}`, t.sap_period.lines, t.sap_period.revenue_paise, true],
  ];
  return (
    <div className="space-y-3 px-4 py-3">
      <div className="overflow-x-auto">
      <table className="num w-full min-w-[460px] text-sm">
        <tbody>
          {rows.map(([label, n, amount, bold]) => (
            <tr key={label} className={cn("border-t border-slate-100 first:border-0", bold && "font-semibold")}>
              <td className="py-2 pr-3">{label}</td>
              <td className="py-2 pr-3 text-right text-xs text-slate-500">{n === null ? "" : `${number(n)} ${label.startsWith("Billing") ? "rows" : "lines"}`}</td>
              <td className="py-2 text-right whitespace-nowrap">{rupees(amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {Object.keys(run.summary.other_periods).length > 0 && (
        <p className="text-xs text-slate-500">
          Other periods in the dump, not compared:{" "}
          {Object.entries(run.summary.other_periods).map(([p, s]) => `${p} (${number(s.lines)} lines, ${rupees(s.amount_paise)})`).join(" · ")}
        </p>
      )}
    </div>
  );
}

const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function RunNextStep({ run, onReview }: { run: Run; onReview: () => void }) {
  const user = useUser();
  const pending = run.pending_decisions;
  if (run.state === "approved")
    return (
      <NextStep tone="done" title="Approved and locked"
        action={can(user, "maker") ? (run.close
          ? <LinkButton to={`/revenue/close/${run.close.month}`}><FileStack size={16} /> Open the month</LinkButton>
          : <LinkButton to={`/revenue/stage3/new?stage2=${run.id}`}><FileStack size={16} /> Start stage 3</LinkButton>) : undefined}>
        Approved by {run.approved_by} on {dateTime(run.approved_at)}. Download the Excel and the Rev Dump Final for the file; next, the manual entries (stage 3).
      </NextStep>
    );
  if (run.state === "submitted")
    return can(user, "checker") ? (
      <NextStep tone="todo" title="Waiting for your approval" action={<Button onClick={() => scrollTo("signoff")}><CheckCircle2 size={16} /> Check and approve</Button>}>
        Submitted by {run.submitted_by}. Look through the decisions on Frequency, Vertical and Parent IO, then approve or send it back with a comment.
      </NextStep>
    ) : (
      <NextStep tone="wait" title="Waiting for the checker">Submitted by {run.submitted_by} on {dateTime(run.submitted_at)}.</NextStep>
    );
  if (!can(user, "maker") && !can(user, "checker")) return <NextStep tone="wait" title="Being prepared">A maker is preparing this reconciliation.</NextStep>;
  if (pending > 0)
    return (
      <NextStep tone="todo" title={`${number(pending)} item${pending === 1 ? "" : "s"} need${pending === 1 ? "s" : ""} your decision`}
        action={<Button onClick={onReview}><ListChecks size={16} /> Review first difference</Button>}>
        EMSIS and SAP disagree by more than the rounding limit on {pending === run.decisions_needed ? "these" : `${number(pending)} of ${number(run.decisions_needed)}`} items across
        Frequency, Vertical and Parent IO. Open each one, see which orders sit behind it, and mark it Accepted or Needs fix.
      </NextStep>
    );
  if (!run.controls_ok)
    return <NextStep tone="todo" title="Control checks do not tie">A total or line count does not add up, so this run cannot be submitted. Check the files.</NextStep>;
  return can(user, "maker") ? (
    <NextStep tone="done" title="Ready to submit for approval" action={<Button onClick={() => scrollTo("signoff")}><Send size={16} /> Submit</Button>}>
      Every difference has a decision and the control checks tie.
    </NextStep>
  ) : (
    <NextStep tone="wait" title="Ready for the maker to submit">Every difference has a decision.</NextStep>
  );
}

type TabValue = ViewParam | "manual";

export function Stage2RunPage() {
  const id = Number(useParams().id);
  const client = useQueryClient();
  const [tab, setTab] = useState<TabValue>("frequency");
  const [openFirst, setOpenFirst] = useState(0);
  const run = useQuery({ queryKey: ["stage2-run", id], queryFn: () => api<Run>(`/api/revenue/stage2/runs/${id}`) });

  if (run.isLoading) return <PageLoader />;
  if (!run.data)
    return (
      <div className="space-y-5">
        <PageHeader title="Stage 2 reconciliation not found" crumbs={[{ label: "Stage 2", to: "/revenue/stage2" }, { label: `Run #${id}` }]} />
        <Alert level="error">{run.error?.message ?? "Run not found"}</Alert>
      </div>
    );
  const r = run.data;
  const t = r.totals;
  const month = monthLabel(r.month);
  const decided = r.decisions_needed - r.pending_decisions;
  const review = () => {
    const first = (r.params ?? PARAMS).find((p) => r.pending_by_param[p] > 0) ?? "frequency";
    setTab(first);
    setOpenFirst((n) => n + 1);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 2", to: "/revenue/stage2" }, { label: month }]}
        title={month}
        tabTitle={`Revenue reco stage 2 ${month}`}
        badge={<StateBadge state={r.state} />}
        description={
          <>
            Final EMSIS (from <Link to={`/runs/${r.stage1_run_id}`} className="text-brand-700 hover:underline">stage 1 run #{r.stage1_run_id}</Link>) against SAP period {r.period} ·
            rounding limit {rupees(r.tolerance_paise)} · masters v{r.masters_version}
            {r.uploads.ptoc ? <> · PTOC {r.uploads.ptoc.file_name}</> : <> · Parent IOs from the masters (earlier run)</>} · run #{r.id}
          </>
        }
        actions={
          <>
            <AnchorButton href={`/api/revenue/stage2/runs/${r.id}/rev-dump-final`} title="The SAP dump as exported, plus Finance's Frequency, Freq Name, Vertical, Category, Parent IO and AA columns">
              <FileSpreadsheet size={16} /> Rev Dump Final
            </AnchorButton>
            <AnchorButton href={`/api/revenue/stage2/runs/${r.id}/excel`}>
              <Download size={16} /> Reco Excel
            </AnchorButton>
          </>
        }
      />

      {r.stage1_state !== "approved" && r.state !== "approved" && (
        <Alert level="warning">
          Stage 1 run #{r.stage1_run_id} is not approved yet ({r.stage1_state === "submitted" ? "awaiting approval" : "draft"}); its EMSIS rows may still change.
        </Alert>
      )}
      {r.summary.problems.map((p, i) => <Alert key={i} level={p.level}>{p.message}</Alert>)}

      <RunNextStep run={r} onReview={review} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Billing (Final EMSIS)" value={rupeesShort(t.emsis.net_paise)} sub={rupees(t.emsis.net_paise)}
          hint="Net Amount of the EMSIS rows stage 1 counted (the Final EMSIS main sheet), after the exclusion rules and Brand Placement fills." />
        <Stat label="SAP system postings" value={rupeesShort(t.sap_system.revenue_paise)} sub={`+ manual ${rupees(t.sap_manual.revenue_paise)}`}
          hint={`SAP revenue for ${r.period}, sign turned positive, without the manual (Type SS) entries.`} />
        <Stat label="Difference" value={rupeesShort(t.difference_paise)} sub={rupees(t.difference_paise)}
          tone={Math.abs(t.difference_paise) > r.tolerance_paise ? "bad" : "good"}
          hint="Billing minus SAP system postings: Finance's EMSIS Net Amount + SAP amount." />
        <Stat label="Decisions made" value={`${number(decided)} / ${number(r.decisions_needed)}`}
          sub={r.pending_decisions ? `${number(r.pending_decisions)} still to decide` : "all decided"}
          tone={r.pending_decisions ? "warn" : "good"} progress={{ value: decided, max: r.decisions_needed }}
          hint="Every Difference or Only-in item above the rounding limit, on Frequency, Vertical or Parent IO, needs a person's decision." />
      </div>

      <Card>
        <Tabs
          label="Work on this run"
          value={tab}
          onChange={setTab}
          tabs={[
            ...(r.params ?? PARAMS).map((p) => ({ value: p as TabValue, label: PARAM_LABEL[p], count: r.pending_by_param[p], attention: true })),
            { value: "manual" as TabValue, label: "Doc check · manual entries", count: t.sap_manual.entries },
            { value: "order" as TabValue, label: "By order", count: r.summary.item_counts.order },
          ]}
        />
        <div className="p-4">
          {tab === "manual" ? <ManualTab run={r} /> : <ParamTab key={tab} run={r} param={tab} openFirst={openFirst} />}
        </div>
      </Card>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <Fold icon={<Scale size={18} />} title="How EMSIS and SAP tie" description="Billing → differences → SAP system postings → manual entries → SAP total" defaultOpen>
            <Bridge run={r} />
          </Fold>
          <ControlsCard controls={r.summary.controls} footer={<>Files: {r.summary.files.emsis.file_name} and {r.summary.files.sap.file_name}</>} />
        </div>
        <div id="signoff" className="scroll-mt-6 lg:sticky lg:top-6">
          {r.close ? <MonthSignOff close={r.close} /> : (
            <SignOff
              run={r}
              apiBase={`/api/revenue/stage2/runs/${r.id}`}
              onChanged={(updated) => {
                client.setQueryData(["stage2-run", r.id], updated);
                client.invalidateQueries({ queryKey: ["stage2-runs"] });
              }}
              checks={[
                { label: "Control totals tie", ok: r.controls_ok },
                {
                  label: r.pending_decisions
                    ? `${number(r.pending_decisions)} of ${number(r.decisions_needed)} items need a decision`
                    : `Every item has a decision (${number(r.decisions_needed)})`,
                  ok: r.pending_decisions === 0,
                  hint: r.pending_decisions ? <>Press Review first difference at the top. <Hint text="Frequency, Vertical and Parent IO each count separately: one RO short in SAP can show on all three." /></> : undefined,
                },
              ]}
            />
          )}
        </div>
      </div>
    </div>
  );
}
