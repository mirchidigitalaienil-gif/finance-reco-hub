import { useMutation, useQuery } from "@tanstack/react-query";
import type { ColDef } from "ag-grid-community";
import { CheckCircle2, Download, History, Link2, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { Drawer } from "../../components/Drawer";
import { Grid, rupeeCol } from "../../components/Grid";
import { useToast } from "../../components/toast";
import { Alert, AnchorButton, Badge, Button, Card, EmptyState, Field, Input, PageHeader, PageLoader, Select, Stat, cn } from "../../components/ui";
import { api, post, put, query } from "../../lib/api";
import { itemLine, lineText, monthName, type BankRunListItem, type Register, type RegisterItem } from "../../lib/bank";
import { number, rupees } from "../../lib/format";
import { levelLabel } from "../../lib/labels";
import { BulkDecide, LineDetail, ReviewBox, useRunActions } from "./BankRun";

const ref = (i: RegisterItem) => [...new Set([i.data.doc_no, i.side === "sap" ? i.data.assignment || i.data.reference || i.data.check_no : i.data.reference].filter(Boolean))].join(" · ");

/**
 * The open items register: every SAP or bank line still open at the end of the run (week, or month for
 * older runs) it came from. Each run shows only its own lines; older ones live here until they clear, with one decision.
 */
export function BankRegister() {
  const user = useUser();
  const toast = useToast();
  const refresh = useRunActions();
  const [params, setParams] = useSearchParams();
  const runs = useQuery({ queryKey: ["bank-runs"], queryFn: () => api<BankRunListItem[]>("/api/bank/runs") });
  const accounts = [...new Set((runs.data ?? []).map((r) => r.account))].sort();
  const account = params.get("account") || accounts[0] || "";
  const before = params.get("before") || undefined;
  const status = (params.get("status") as Register["status"]) || "open";
  const [search, setSearch] = useState("");
  const [view, setView] = useState<"look" | "all">("look");
  const set = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) v ? next.set(k, v) : next.delete(k);
    setParams(next, { replace: true });
  };
  const reg = useQuery({
    queryKey: ["bank-register", account, before ?? "now", status, search],
    queryFn: () => api<Register>(`/api/bank/register${query({ account, before, status, q: search })}`),
    enabled: !!account,
  });
  const [sapSel, setSapSel] = useState<RegisterItem[]>([]);
  const [bankSel, setBankSel] = useState<RegisterItem[]>([]);
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState<RegisterItem | null>(null);
  const decideMany = useMutation({
    mutationFn: (v: { decision: string; comment: string }) =>
      put<{ decided: number }>("/api/bank/register/decisions", { account, items: [...sapSel, ...bankSel].map((i) => i.id), ...v }),
    onSuccess: (r) => {
      toast(`Saved the decision for ${number(r.decided)} items`);
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const [asideReason, setAsideReason] = useState("");
  const setAside = useMutation({
    mutationFn: () => post<{ set_aside: number; run: { month: string } }>("/api/bank/register/set-aside",
      { account, items: [...sapSel, ...bankSel].map((i) => i.id), reason: asideReason }),
    onSuccess: (r) => {
      toast(`Set aside ${number(r.set_aside)} items from ${monthName(r.run.month)} on; they are no longer in its BRS`);
      setAsideReason("");
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const match = useMutation({
    mutationFn: () => post<{ run: { id: number; month: string } }>("/api/bank/register/match", { account, items: [...sapSel, ...bankSel].map((i) => i.id), reason }),
    onSuccess: (r) => {
      toast(`Matched ${sapSel.length + bankSel.length} items in ${monthName(r.run.month)}`);
      setReason("");
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });

  const cols = useMemo((): ColDef<RegisterItem>[] => [
    { field: "origin_month", headerName: "From", width: 170, valueFormatter: (p) => (p.value ? monthName(p.value) : "") },
    { field: "date", width: 110 },
    { field: "age", headerName: "Age", width: 120 },
    { colId: "ref", headerName: "Document / reference", valueGetter: (p) => (p.data ? ref(p.data) : ""), width: 200 },
    { colId: "text", headerName: "Description", valueGetter: (p) => (p.data ? lineText(itemLine(p.data)) : ""), flex: 1, minWidth: 170, tooltipValueGetter: (p) => (p.data ? lineText(itemLine(p.data)) : "") },
    { field: "amount", headerName: "Amount", ...rupeeCol, width: 140 },
    status === "open"
      ? { field: "category", headerName: "Why it is open", flex: 1.2, minWidth: 230, tooltipField: "category" }
      : { colId: "cleared", headerName: "Cleared", valueGetter: (p) => (p.data?.cleared_month ? `${monthName(p.data.cleared_month)} · ${levelLabel(p.data.cleared_how?.level ?? "")}` : "open"), flex: 1.2, minWidth: 230 },
    {
      colId: "decision",
      headerName: "Decision",
      valueGetter: (p) => p.data?.decision ?? "",
      cellRenderer: (p: { value: string; data?: RegisterItem }) => (
        <span className="flex h-full items-center">{p.value ? <Badge>{p.value}</Badge> : p.data?.cleared_month ? null : <Badge tone="warn">Needed</Badge>}</span>
      ),
      width: 120,
    },
  ], [status]);

  const latest = reg.data?.latest_run;
  const maker = can(user, "maker") && status === "open" && !before && latest?.state === "draft";
  const decider = (can(user, "maker") || can(user, "checker")) && status === "open";
  const loaded = reg.data?.items ?? [];
  // Open items with a decision are explained: hidden by default, one click away.
  const undecided = loaded.filter((i) => !i.decision);
  const items = status === "open" && view === "look" ? undecided : loaded;
  const sap = items.filter((i) => i.side === "sap");
  const bank = items.filter((i) => i.side === "bank");
  const sapSum = sapSel.reduce((s, i) => s + i.amount, 0);
  const bankSum = bankSel.reduce((s, i) => s + i.amount, 0);
  const selected = sapSel.length + bankSel.length;
  const current = open ? (items.find((i) => i.id === open.id) ?? open) : null;
  const t = reg.data?.totals;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Open items register"
        crumbs={[{ label: "Bank reco", to: "/bank" }, { label: "Open items register" }]}
        description="Every SAP or bank line still open at the end of the week it came from. Each week's run shows only its own lines; older ones wait here until a later week clears them. A decision is made once and stays with the item."
        actions={account && <AnchorButton href={`/api/bank/register/excel${query({ account })}`} variant="secondary"><Download size={16} /> Download (Excel)</AnchorButton>}
      />

      <Card className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Bank account">
          <Select value={account} onChange={(e) => set({ account: e.target.value, before: undefined })} aria-label="Bank account">
            {accounts.map((a) => <option key={a} value={a}>{a}</option>)}
          </Select>
        </Field>
        <Field label="Show">
          <Select value={status} onChange={(e) => set({ status: e.target.value === "open" ? undefined : e.target.value })} aria-label="Status">
            <option value="open">Still open</option>
            <option value="cleared">Cleared</option>
            <option value="all">All</option>
          </Select>
        </Field>
        <Field label="As at" hint={before ? "Items brought forward into that period" : "Today: everything still open"}>
          <Select value={before ?? ""} onChange={(e) => set({ before: e.target.value || undefined })} aria-label="As at period">
            <option value="">Now</option>
            {(runs.data ?? []).filter((r) => r.account === account).map((r) => r.month).sort().reverse()
              .map((m) => <option key={m} value={m}>{m.length === 10 ? `Into the ${monthName(m)}` : `Start of ${monthName(m)}`}</option>)}
          </Select>
        </Field>
        <Field label="Search">
          <div className="relative">
            <Search size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <Input type="search" placeholder="Document, reference, party" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" aria-label="Search the register" />
          </div>
        </Field>
      </Card>

      {!account ? (
        <Card><EmptyState icon={<History size={22} />} title="No bank reconciliations yet">The register fills as weeks are reconciled.</EmptyState></Card>
      ) : reg.isLoading ? (
        <PageLoader />
      ) : reg.error ? (
        <Alert level="error">{reg.error.message}</Alert>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="In SAP, not in the bank" value={number(t!.sap.lines)} sub={rupees(t!.sap.amount)} />
            <Stat label="In the bank, not in SAP" value={number(t!.bank.lines)} sub={rupees(t!.bank.amount)} />
            <Stat label="Still need a decision" value={number(t!.sap.undecided + t!.bank.undecided)} tone={t!.sap.undecided + t!.bank.undecided ? "warn" : "good"}
              sub="decided once, kept every week" />
            <Stat label={`Latest ${(latest && latest.month.length === 10 ? "week" : "month")}`} value={latest ? monthName(latest.month) : "—"} sub={latest ? <Link to={`/bank/runs/${latest.id}`} className="text-brand-700 hover:underline">run #{latest.id} · {latest.state}</Link> : undefined} />
          </div>
          {(reg.data!.by_month.length > 0 || reg.data!.by_age.length > 0) && (
            <div className="flex flex-wrap gap-1.5 text-xs">
              {reg.data!.by_month.map((m) => <Badge key={m.month} tone="neutral">From {monthName(m.month)}: {number(m.lines)}</Badge>)}
              <span className="mx-1 text-slate-300">|</span>
              {reg.data!.by_age.map((a) => <Badge key={a.age} tone={a.age === "over 90 days" ? "warn" : "neutral"}>{a.age}: {number(a.lines)}</Badge>)}
            </div>
          )}
          {status === "open" && !before && latest && latest.state !== "draft" && (
            <Alert level="info">The latest {(latest && latest.month.length === 10 ? "week" : "month")} ({monthName(latest.month)}) is {latest.state}. Matching items by hand clears them in the latest draft {(latest && latest.month.length === 10 ? "week" : "month")}: start the next {(latest && latest.month.length === 10 ? "week" : "month")}'s run first.</Alert>
          )}
          {status === "open" && (
            <div className="flex flex-wrap items-center gap-2 text-sm" role="radiogroup" aria-label="Which items to show">
              <span className="text-slate-500">Show</span>
              {([["look", `Not decided yet (${number(undecided.length)})`], ["all", `All still open (${number(loaded.length)})`]] as const).map(([value, label]) => (
                <button key={value} type="button" role="radio" aria-checked={view === value}
                  onClick={() => { setView(value); setSapSel([]); setBankSel([]); }}
                  className={cn("rounded-full border px-3 py-1", view === value ? "border-brand-600 bg-brand-50 font-medium text-brand-700" : "border-slate-300 text-slate-600 hover:bg-slate-50")}>
                  {label}
                </button>
              ))}
              {view === "look" && loaded.length > undecided.length && (
                <span className="text-xs text-slate-500">{number(loaded.length - undecided.length)} hidden: decided, still open until a later week clears them</span>
              )}
            </div>
          )}
          {decider && <p className="text-sm text-slate-600">Tick items to give them one decision.{maker && ` To match items by hand, tick items on both sides whose totals agree, give a reason and press Match. They clear in ${monthName(latest!.month)}, the latest ${(latest && latest.month.length === 10 ? "week" : "month")}.`}</p>}

          {items.length === 0 ? (
            <Card><EmptyState icon={<CheckCircle2 size={22} />} title={status === "open" ? (view === "look" && loaded.length ? "Every open item has a decision" : "Nothing open") : "Nothing here"}>{status === "open" ? (view === "look" && loaded.length ? `Choose "All still open" to see the ${number(loaded.length)} decided items.` : "Every earlier item has cleared.") : "No items match."}</EmptyState></Card>
          ) : (
            <>
              <div>
                <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold">In SAP, not yet in the bank <Badge tone="neutral">{number(sap.length)}</Badge></h3>
                <Grid rows={sap} columns={cols} getRowId={(i) => String(i.id)} onRowClick={setOpen} onSelect={decider ? setSapSel : undefined} height={400} emptyText="Nothing on the SAP side" />
              </div>
              <div>
                <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold">In the bank, not yet in SAP <Badge tone="neutral">{number(bank.length)}</Badge></h3>
                <Grid rows={bank} columns={cols} getRowId={(i) => String(i.id)} onRowClick={setOpen} onSelect={decider ? setBankSel : undefined} height={400} emptyText="Nothing on the bank side" />
              </div>
            </>
          )}

          {decider && selected > 0 && (
            <div className="sticky bottom-4 z-10 space-y-3 rounded-xl border border-slate-300 bg-white p-3 shadow-lg">
              <BulkDecide count={selected} saving={decideMany.isPending} error={decideMany.error} onSave={(decision, comment) => decideMany.mutate({ decision, comment })} />
              {maker && (
                <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-sm">
                  <span className="font-medium">Set aside {number(selected)} selected</span>
                  <Input placeholder="Why they are not needed, e.g. March cut-over entry" value={asideReason} onChange={(e) => setAsideReason(e.target.value)} className="min-w-0 flex-1 basis-60" />
                  <Button variant="secondary" disabled={asideReason.trim().length < 5} loading={setAside.isPending} onClick={() => setAside.mutate()}>Set aside {number(selected)}</Button>
                  {setAside.error && <Alert level="error" className="w-full">{setAside.error.message}</Alert>}
                </div>
              )}
              {maker && (
              <div className="num flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-slate-100 pt-3 text-sm">
                <span>SAP <b>{rupees(sapSum)}</b> <span className="text-slate-500">({sapSel.length})</span></span>
                <span>Bank <b>{rupees(bankSum)}</b> <span className="text-slate-500">({bankSel.length})</span></span>
                <span className={cn("font-medium", sapSum - bankSum === 0 ? "text-emerald-700" : "text-red-700")}>Difference {rupees(sapSum - bankSum)}</span>
                <Input placeholder="Reason for the manual match (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} className="min-w-0 flex-1 basis-60" />
                <Button disabled={reason.trim().length < 5} loading={match.isPending} onClick={() => match.mutate()}><Link2 size={16} /> Match {selected} items</Button>
              </div>
              )}
              {match.error && <Alert level="error" className="mt-2">{match.error.message}</Alert>}
            </div>
          )}
        </>
      )}

      {current && (
        <Drawer subtitle={`${current.side === "sap" ? "In SAP, not in the bank" : "In the bank, not in SAP"} · from ${monthName(current.origin_month)}`} title={rupees(current.amount)} onClose={() => setOpen(null)}>
          <LineDetail line={itemLine(current)} />
          <p className="text-sm text-slate-600">
            First open in <Link to={`/bank/runs/${current.origin_run_id}`} className="text-brand-700 hover:underline">{monthName(current.origin_month)} (run #{current.origin_run_id})</Link>
            {current.cleared_month && current.cleared_run_id && (
              <> · cleared in <Link to={`/bank/runs/${current.cleared_run_id}`} className="text-brand-700 hover:underline">{monthName(current.cleared_month)}</Link> ({levelLabel(current.cleared_how?.level ?? "")})</>
            )}
          </p>
          {!current.cleared_month && (
            <ReviewBox key={current.id} target={`item:${current.id}`} review={itemLine(current).review} url={`/api/bank/register/items/${current.id}/decision`} />
          )}
        </Drawer>
      )}
    </div>
  );
}
