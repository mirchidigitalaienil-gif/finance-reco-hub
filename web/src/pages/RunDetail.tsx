import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColDef } from "ag-grid-community";
import { CheckCircle2, Download, FileSpreadsheet, ListChecks, Scale, Search, Send } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";

import { can, useUser } from "../auth";
import { ControlsCard } from "../components/Controls";
import { Grid, moneyCol, rupeeCol } from "../components/Grid";
import { MonthSignOff } from "../components/MonthSignOff";
import { SignOff } from "../components/SignOff";
import {
  Alert,
  AnchorButton,
  Badge,
  Button,
  Card,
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
} from "../components/ui";
import { api, query, STATUSES, type KeyRow, type Page, type Run, type SourceRow } from "../lib/api";
import { dateTime, hundredths, monthLabel, number, rupees, rupeesShort } from "../lib/format";
import { STATUS_HINT, TERMS } from "../lib/labels";
import type { Stage2RunListItem } from "../lib/stage2";
import { KeyDrawer } from "./KeyDrawer";

const PAGE_SIZE = 200;
const NEEDS_REVIEW = ["Amount difference", "Duration difference"];

function TotalsTable({ run }: { run: Run }) {
  const { obr, emsis } = run.summary.sides;
  const bpObr = obr.adjustments?.brand_placement;
  const bpEmsis = emsis.adjustments?.brand_placement;
  const lines: [string, keyof typeof obr][] = [
    ["Whole file", "file"],
    ["Left out by rules", "excluded"],
    ["No RO / Agreement ID", "missing_id"],
    ["Compared in this reco", "included"],
  ];
  return (
    <table className="num w-full min-w-[520px] text-sm">
      <thead className="text-left text-xs font-medium text-slate-500">
        <tr>
          <th className="py-1.5 font-medium" />
          <th className="py-1.5 text-right font-medium">OBR</th>
          <th className="py-1.5 text-right font-medium">EMSIS</th>
          <th className="py-1.5 text-right font-medium">Difference</th>
        </tr>
      </thead>
      <tbody>
        {obr.as_exported && emsis.as_exported && bpObr && bpEmsis && (
          <>
            <tr className="border-t border-slate-100 text-slate-600">
              <td className="py-2 pr-2">
                As exported
                <div className="text-xs font-normal text-slate-500">{number(obr.as_exported.rows)} / {number(emsis.as_exported.rows)} rows</div>
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(obr.as_exported.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(emsis.as_exported.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(obr.as_exported.net_paise - emsis.as_exported.net_paise)}</td>
            </tr>
            <tr className="border-t border-slate-100 bg-amber-50/50">
              <td className="py-2 pr-2">
                <span className="inline-flex items-center gap-1">
                  + Brand Placement filled from ER Net Amount
                  <Hint text="Rows whose Comm / Commercial type Name or Deal type Name contains Brand Placement and whose Net Amount is 0 take the ER Net Amount, on both files." />
                </span>
                <div className="text-xs font-normal text-slate-500">{number(bpObr.rows)} / {number(bpEmsis.rows)} rows</div>
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(bpObr.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(bpEmsis.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(bpObr.net_paise - bpEmsis.net_paise)}</td>
            </tr>
          </>
        )}
        {lines.map(([label, part]) => {
          const o = obr[part] as { rows: number; net_paise: number };
          const e = emsis[part] as { rows: number; net_paise: number };
          return (
            <tr key={part} className={cn("border-t border-slate-100", part === "included" && "border-t-2 border-slate-200 font-semibold")}>
              <td className="py-2 pr-2">
                {label}
                <div className="text-xs font-normal text-slate-500">
                  {number(o.rows)} / {number(e.rows)} rows
                </div>
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(o.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(e.net_paise)}</td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">{rupees(o.net_paise - e.net_paise)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function ExclusionsTable({ run }: { run: Run }) {
  const { obr, emsis } = run.summary.sides;
  return (
    <table className="num w-full min-w-[480px] text-sm">
      <thead className="text-left text-xs font-medium text-slate-500">
        <tr>
          <th className="py-1.5 font-medium">Rule</th>
          <th className="py-1.5 text-right font-medium">OBR</th>
          <th className="py-1.5 text-right font-medium">EMSIS</th>
        </tr>
      </thead>
      <tbody>
        {run.summary.rules.map((rule) => {
          const o = obr.excluded_by_rule[rule.name] ?? { rows: 0, net_paise: 0 };
          const e = emsis.excluded_by_rule[rule.name] ?? { rows: 0, net_paise: 0 };
          return (
            <tr key={rule.name} className="border-t border-slate-100">
              <td className="py-2 pr-2">
                {rule.name}
                <div className="text-xs text-slate-500">
                  {rule.field} = {rule.values.join(", ")}
                </div>
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">
                {rupees(o.net_paise)}
                <div className="text-xs text-slate-500">{number(o.rows)} rows</div>
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">
                {rupees(e.net_paise)}
                <div className="text-xs text-slate-500">{number(e.rows)} rows</div>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function SummaryBody({ run }: { run: Run }) {
  const [view, setView] = useState<"totals" | "rules">("totals");
  return (
    <div className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-500">
          {view === "totals" ? "How each file's total splits into rows compared, rows left out by rules and rows without an ID." : "Rows each exclusion rule left out, on both sides."}
        </p>
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs" role="group" aria-label="Summary view">
          {([
            ["totals", "Totals"],
            ["rules", "By rule"],
          ] as const).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={view === value}
              onClick={() => setView(value)}
              className={cn("rounded-md px-2.5 py-1 font-medium", view === value ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900")}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="overflow-x-auto">{view === "totals" ? <TotalsTable run={run} /> : <ExclusionsTable run={run} />}</div>
    </div>
  );
}

function KeysTab({ run, openFirst }: { run: Run; openFirst: number }) {
  const [statuses, setStatuses] = useState<string[]>(NEEDS_REVIEW);
  const [search, setSearch] = useState("");
  const [hideZero, setHideZero] = useState(false);
  const [unreviewed, setUnreviewed] = useState(false);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<KeyRow | null>(null);

  const params = { status: statuses, q: search.trim(), hide_zero: hideZero, unreviewed, page, page_size: PAGE_SIZE };
  const keys = useQuery({
    queryKey: ["keys", run.id, params],
    queryFn: () => api<Page<KeyRow>>(`/api/revenue/runs/${run.id}/keys${query(params)}`),
    placeholderData: keepPreviousData,
  });

  const columns = useMemo(
    (): ColDef<KeyRow>[] => [
      { field: "key", headerName: "RO & Agreement ID", pinned: "left", width: 150, cellClass: "font-medium" },
      {
        field: "status",
        width: 175,
        cellRenderer: (p: { value: string; data?: KeyRow }) => (
          <span className="flex h-full items-center gap-1.5">
            <Badge>{p.value}</Badge>
            {p.data?.zero_value && <span className="text-[11px] text-slate-400">₹0</span>}
          </span>
        ),
      },
      { field: "obr_paise", headerName: "Bookings (OBR)", ...rupeeCol, cellClassRules: {}, width: 155 },
      { field: "emsis_paise", headerName: "Billing (EMSIS)", ...rupeeCol, cellClassRules: {}, width: 155 },
      {
        field: "gap_paise",
        headerName: "Difference",
        ...rupeeCol,
        width: 130,
        cellClassRules: { "text-red-700 font-medium": (p) => Math.abs(p.value ?? 0) > run.tolerance_paise },
      },
      // Duration is in seconds and only counts rows priced per 10 seconds or per count (not CPM / CPV).
      { field: "obr_duration_x100", headerName: "OBR duration (sec)", valueFormatter: (p) => hundredths(p.value), ...moneyCol, width: 130 },
      { field: "emsis_duration_x100", headerName: "EMSIS duration (sec)", valueFormatter: (p) => hundredths(p.value), ...moneyCol, width: 135 },
      {
        field: "gap_duration_x100",
        headerName: "Duration difference",
        valueFormatter: (p) => hundredths(p.value),
        ...moneyCol,
        width: 130,
        cellClassRules: { "text-amber-700 font-medium": (p) => (p.value ?? 0) !== 0 },
      },
      {
        colId: "review",
        headerName: "Decision",
        valueGetter: (p) => (p.data?.review ? `${p.data.review.decision ?? "Comment"}: ${p.data.review.comment}` : ""),
        cellRenderer: (p: { data?: KeyRow }) => {
          const review = p.data?.review;
          if (!review) return NEEDS_REVIEW.includes(p.data?.status ?? "") ? <span className="flex h-full items-center"><Badge tone="warn">Needed</Badge></span> : null;
          return (
            <span className="flex h-full items-center gap-1.5" title={review.comment}>
              {review.decision ? <Badge>{review.decision}</Badge> : <Badge tone="neutral">Comment</Badge>}
              <span className="truncate text-slate-600">{review.comment}</span>
            </span>
          );
        },
        flex: 1,
        minWidth: 220,
      },
    ],
    [run.tolerance_paise],
  );

  const toggle = (s: string) => {
    setPage(1);
    setStatuses((current) => (current.includes(s) ? current.filter((x) => x !== s) : [...current, s]));
  };
  const preset = (value: string[]) => {
    setStatuses(value);
    setPage(1);
  };
  const items = keys.data?.items ?? [];
  const total = keys.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const isNeedsReview = statuses.length === NEEDS_REVIEW.length && NEEDS_REVIEW.every((s) => statuses.includes(s));
  // The open row as it is now (reviews refresh the list); falls back to the snapshot if it left the filter.
  const current = open ? (items.find((k) => k.key === open.key) ?? open) : null;
  // "Review first difference" at the top of the page opens the first key still without a decision.
  const handled = useRef(0);
  useEffect(() => {
    if (!openFirst || handled.current === openFirst || !keys.data) return;
    handled.current = openFirst;
    const first = items.find((k) => !k.review?.decision) ?? items[0];
    if (first) setOpen(first);
  }, [openFirst, keys.data, items]);

  return (
    <div className="space-y-3">
      <p className="flex items-center gap-1 text-sm text-slate-600">
        Each row is one Release Order + Agreement ID, with all its OBR and EMSIS rows added up. Click a row to see where the difference is and record a decision.
        <Hint text={TERMS.key} />
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <span className="mr-1 text-xs font-medium text-slate-500">Show</span>
        <button
          onClick={() => preset(NEEDS_REVIEW)}
          className={cn("rounded-full border px-3 py-1 text-xs font-medium", isNeedsReview ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50")}
        >
          Needs a decision
        </button>
        <button
          onClick={() => preset([])}
          className={cn("rounded-full border px-3 py-1 text-xs font-medium", statuses.length === 0 ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50")}
        >
          All
        </button>
        <span className="mx-1 hidden h-5 w-px bg-slate-200 sm:block" />
        {STATUSES.map((s) => {
          const on = statuses.includes(s);
          return (
            <button
              key={s}
              onClick={() => toggle(s)}
              aria-pressed={on}
              title={STATUS_HINT[s]}
              className={cn(
                "num rounded-full px-3 py-1 text-xs ring-1 ring-inset transition-colors",
                on ? cn(statusTone[s], "font-medium ring-2") : "text-slate-600 ring-slate-300 hover:bg-slate-50",
              )}
            >
              {s} · {number(run.statuses[s]?.keys ?? 0)}
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <div className="relative w-full sm:w-72">
          <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <Input
            type="search"
            placeholder="Search RO & Agreement ID, e.g. 2994&0"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="pl-9"
            aria-label="Search keys"
          />
        </div>
        <label className="flex items-center gap-1.5 text-slate-700">
          <input type="checkbox" className="accent-brand-600" checked={hideZero} onChange={(e) => { setHideZero(e.target.checked); setPage(1); }} /> Hide ₹0 keys
        </label>
        <label className="flex items-center gap-1.5 text-slate-700">
          <input type="checkbox" className="accent-brand-600" checked={unreviewed} onChange={(e) => { setUnreviewed(e.target.checked); setPage(1); }} /> Not yet reviewed
        </label>
        <span className="ml-auto flex items-center gap-3">
          <span className="num text-xs text-slate-500">
            {number(total)} keys {keys.isFetching && "· updating…"}
          </span>
          <Pager page={page} pages={pages} onPage={setPage} />
        </span>
      </div>
      <Grid
        rows={items}
        columns={columns}
        onRowClick={setOpen}
        getRowId={(r) => r.key}
        emptyText={isNeedsReview ? "No differences need a decision" : "Nothing matches these filters"}
      />
      {current && (
        <KeyDrawer
          runId={run.id}
          runState={run.state}
          item={current}
          items={items}
          onNavigate={setOpen}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}

function RowsTab({ run, kind }: { run: Run; kind: "excluded" | "missing" }) {
  const [page, setPage] = useState(1);
  const params = { kind, page, page_size: 500 };
  const rows = useQuery({
    queryKey: ["rows", run.id, params],
    queryFn: () => api<Page<SourceRow>>(`/api/revenue/runs/${run.id}/rows${query(params)}`),
    placeholderData: keepPreviousData,
  });
  const columns = useMemo<ColDef<SourceRow>[]>(
    () => [
      { field: "source", width: 90, valueFormatter: (p) => String(p.value).toUpperCase() },
      { field: "excel_row", headerName: "Sheet row", width: 100 },
      ...(kind === "excluded" ? [{ field: "excluded_rule" as const, headerName: "Rule", width: 170 }] : []),
      { field: "key", headerName: "RO & Agreement ID", width: 150 },
      { field: "deal_group", headerName: "Deal type Group", width: 150 },
      { field: "gl_account", headerName: "GL", width: 110 },
      { field: "channel_name", headerName: "Channel", width: 190 },
      { field: "agency", flex: 1, minWidth: 180 },
      { field: "net_paise", headerName: "Net amount", ...rupeeCol, width: 150 },
    ],
    [kind],
  );
  const total = rows.data?.total ?? 0;
  if (rows.isLoading) return <PageLoader />;
  if (total === 0)
    return <Alert level="ok">{kind === "missing" ? "Every row has a Release Order or Agreement ID." : "No rows were excluded."}</Alert>;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
        <span>
          {number(total)} rows{" "}
          {kind === "missing" ? "with no Release Order and no Agreement ID; they are not counted in the reco" : "left out of the reco by the exclusion rules"}
        </span>
        <Pager page={page} pages={Math.ceil(total / 500)} onPage={setPage} />
      </div>
      <Grid rows={rows.data?.items ?? []} columns={columns} />
    </div>
  );
}

const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function RunNextStep({ run, differences, onReview }: { run: Run; differences: number; onReview: () => void }) {
  const user = useUser();
  const pending = run.pending_decisions;
  if (run.state === "approved")
    return <NextStep tone="done" title="Approved and locked">Approved by {run.approved_by} on {dateTime(run.approved_at)}. Download the Excel for the file.</NextStep>;
  if (run.state === "submitted")
    return can(user, "checker") ? (
      <NextStep tone="todo" title="Waiting for your approval" action={<Button onClick={() => scrollTo("signoff")}><CheckCircle2 size={16} /> Check and approve</Button>}>
        Submitted by {run.submitted_by}. Look through the decisions, then approve or send it back with a comment.
      </NextStep>
    ) : (
      <NextStep tone="wait" title="Waiting for the checker">Submitted by {run.submitted_by} on {dateTime(run.submitted_at)}. Nothing to do until a checker approves it.</NextStep>
    );
  if (!can(user, "maker") && !can(user, "checker")) return <NextStep tone="wait" title="Being prepared">A maker is preparing this reconciliation.</NextStep>;
  if (pending > 0)
    return (
      <NextStep tone="todo" title={`${pending} difference${pending === 1 ? "" : "s"} need${pending === 1 ? "s" : ""} your decision`}
        action={<Button onClick={onReview}><ListChecks size={16} /> Review first difference</Button>}>
        OBR and EMSIS disagree by more than the rounding limit on {pending === differences ? "these" : `${pending} of ${differences}`} keys. Open each one, see where the difference is, and mark it Accepted or Needs fix.
      </NextStep>
    );
  if (!run.controls_ok)
    return <NextStep tone="todo" title="Control checks do not tie">Check the uploaded files: a total or row count does not add up, so this run cannot be submitted.</NextStep>;
  return can(user, "maker") ? (
    <NextStep tone="done" title="Ready to submit for approval" action={<Button onClick={() => scrollTo("signoff")}><Send size={16} /> Submit</Button>}>
      Every difference has a decision and the control checks tie. Add a note for the checker if you like, then submit.
    </NextStep>
  ) : (
    <NextStep tone="wait" title="Ready for the maker to submit">Every difference has a decision. The maker submits it for your approval next.</NextStep>
  );
}

export function RunDetail() {
  const id = Number(useParams().id);
  const client = useQueryClient();
  const [tab, setTab] = useState<"keys" | "excluded" | "missing">("keys");
  const [openFirst, setOpenFirst] = useState(0);
  const run = useQuery({ queryKey: ["run", id], queryFn: () => api<Run>(`/api/revenue/runs/${id}`) });
  const stage2 = useQuery({
    queryKey: ["stage2-runs", { stage1: id }],
    queryFn: () => api<Stage2RunListItem[]>(`/api/revenue/stage2/runs?stage1_run_id=${id}`),
  });
  const user = useUser();

  if (run.isLoading) return <PageLoader />;
  if (!run.data)
    return (
      <div className="space-y-5">
        <PageHeader title="Reconciliation not found" crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: `Run #${id}` }]} />
        <Alert level="error">{run.error?.message ?? "Run not found"}</Alert>
      </div>
    );
  const r = run.data;
  const s = r.statuses;
  const totalKeys = Object.values(s).reduce((n, x) => n + x.keys, 0);
  const agreed = s["Matched"].keys + s["Rounding"].keys;
  const gap = r.included.obr.net_paise - r.included.emsis.net_paise;
  const differences = s["Amount difference"].keys + s["Duration difference"].keys;
  const decided = differences - r.pending_decisions;
  const month = monthLabel(r.month);

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: month }]}
        title={month}
        tabTitle={`Revenue reco ${month}`}
        badge={<StateBadge state={r.state} />}
        description={<>Bookings (OBR) compared with billing (EMSIS ZEMSIS119) · rounding limit {rupees(r.tolerance_paise)} · run #{r.id}</>}
        actions={
          <>
            {stage2.data?.length ? (
              <LinkButton to={`/revenue/stage2/runs/${stage2.data[0].id}`} variant="secondary" title="The Final EMSIS checked against SAP">
                <Scale size={16} /> Stage 2 · EMSIS vs SAP
              </LinkButton>
            ) : can(user, "maker") && stage2.data ? (
              <LinkButton to={`/revenue/stage2/new?stage1=${r.id}`} variant="secondary" title="Check this Final EMSIS against SAP's revenue dump">
                <Scale size={16} /> Start stage 2
              </LinkButton>
            ) : null}
            <AnchorButton href={`/api/revenue/runs/${r.id}/final-emsis`}
              title={r.summary.logic ? "Finance's worked ZEMSIS119 layout, columns A to BP, with the Gaana / BHD_QAR / NJ / Excluded / GL not considered tabs" : "Made with the earlier logic (before the Brand Placement and duration rules)"}>
              <FileSpreadsheet size={16} /> Download Final EMSIS
            </AnchorButton>
            <AnchorButton href={`/api/revenue/runs/${r.id}/excel`}>
              <Download size={16} /> Reco Excel
            </AnchorButton>
          </>
        }
      />

      {r.summary.problems.map((p, i) => (
        <Alert key={i} level={p.level}>
          {p.message}
        </Alert>
      ))}

      <RunNextStep run={r} differences={differences} onReview={() => { setTab("keys"); setOpenFirst((n) => n + 1); }} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Bookings (OBR)" value={rupeesShort(r.included.obr.net_paise)} sub={rupees(r.included.obr.net_paise)} hint="Net amount of the OBR rows compared in this reco (after exclusion rules)." />
        <Stat label="Billing (EMSIS)" value={rupeesShort(r.included.emsis.net_paise)} sub={rupees(r.included.emsis.net_paise)} hint="Net amount of the EMSIS ZEMSIS119 rows compared in this reco (after exclusion rules)." />
        <Stat
          label="Difference"
          value={rupeesShort(gap)}
          sub={`${((agreed / Math.max(totalKeys, 1)) * 100).toFixed(1)}% of ${number(totalKeys)} keys agree`}
          tone={Math.abs(gap) > r.tolerance_paise ? "bad" : "good"}
          hint={`Bookings minus billing: ${rupees(gap)}. A key agrees when OBR and EMSIS match exactly or within the rounding limit.`}
        />
        <Stat
          label="Decisions made"
          value={`${number(decided)} / ${number(differences)}`}
          sub={r.pending_decisions ? `${number(r.pending_decisions)} still to decide` : "all decided"}
          tone={r.pending_decisions ? "warn" : "good"}
          progress={{ value: decided, max: differences }}
          hint="Every amount or duration difference needs a person's decision before the run can be submitted."
        />
      </div>

      <Card>
        <Tabs
          label="Work on this run"
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "keys", label: "Differences to review", count: r.pending_decisions, attention: true },
            { value: "excluded", label: "Rows left out by rules", count: r.summary.sides.obr.excluded.rows + r.summary.sides.emsis.excluded.rows },
            { value: "missing", label: "Rows without RO / Agreement ID", count: r.summary.sides.obr.missing_id.rows + r.summary.sides.emsis.missing_id.rows, attention: true },
          ]}
        />
        <div className="p-4">
          {tab === "keys" && <KeysTab run={r} openFirst={openFirst} />}
          {tab === "excluded" && <RowsTab run={r} kind="excluded" />}
          {tab === "missing" && <RowsTab run={r} kind="missing" />}
        </div>
      </Card>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <Fold icon={<Scale size={18} />} title="How the totals tie" description="Whole file → left out by rules → compared, for both OBR and EMSIS" defaultOpen>
            <SummaryBody run={r} />
          </Fold>
          <ControlsCard controls={r.summary.controls} footer={<>Files: {r.uploads.obr.file_name} and {r.uploads.emsis.file_name}</>} />
        </div>
        <div id="signoff" className="scroll-mt-6 lg:sticky lg:top-6">
          {r.close ? <MonthSignOff close={r.close} /> : (
            <SignOff
              run={r}
              apiBase={`/api/revenue/runs/${r.id}`}
              onChanged={(updated) => {
                client.setQueryData(["run", r.id], updated);
                client.invalidateQueries({ queryKey: ["runs"] });
              }}
              checks={[
                { label: "Control totals tie", ok: r.controls_ok },
                {
                  label: r.pending_decisions
                    ? `${number(r.pending_decisions)} of ${number(differences)} differences need a decision`
                    : `Every difference has a decision (${number(differences)})`,
                  ok: r.pending_decisions === 0,
                  hint: r.pending_decisions ? "Press Review first difference at the top." : undefined,
                },
              ]}
            />
          )}
        </div>
      </div>
    </div>
  );
}
