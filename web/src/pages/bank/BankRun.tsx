import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColDef } from "ag-grid-community";
import { ChevronLeft, ChevronRight, Download, FileWarning, History, Link2, ListChecks, RotateCcw, Search, Send, Trash2, Unlink, Workflow, CheckCircle2 } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { ControlsCard } from "../../components/Controls";
import { DecisionPicker } from "../../components/Decision";
import { Drawer } from "../../components/Drawer";
import { Grid, rupeeCol } from "../../components/Grid";
import { SignOff } from "../../components/SignOff";
import { useToast } from "../../components/toast";
import {
  Alert,
  AnchorButton,
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  Fold,
  Hint,
  Input,
  LinkButton,
  NextStep,
  PageHeader,
  PageLoader,
  Pager,
  Select,
  Stat,
  StateBadge,
  Tabs,
  Textarea,
  cn,
} from "../../components/ui";
import { ApiError, api, post, put, query, type Page } from "../../lib/api";
import { itemLine, lineRef, lineText, monthName, periodName, periodWord, reviewTarget, type BankLine, type BankMatch, type BankReview, type BankRun as Run, type BankRunListItem, type Register } from "../../lib/bank";
import { dateTime, number, rupees } from "../../lib/format";
import { levelHint, levelLabel, TERMS } from "../../lib/labels";
import { RunFiles } from "./RunFiles";
import { RunSearch } from "./RunSearch";

const isDraftMaker = (run: Run, role: ReturnType<typeof useUser>) => run.state === "draft" && can(role, "maker");

export function useRunActions(runId?: number) {
  const client = useQueryClient();
  return () => {
    if (runId !== undefined) {
      client.invalidateQueries({ queryKey: ["bank-run", runId] });
      client.invalidateQueries({ queryKey: ["bank-lines", runId] });
      client.invalidateQueries({ queryKey: ["bank-matches", runId] });
    } else client.invalidateQueries({ queryKey: ["bank-run"] }); // a register change can touch any month
    client.invalidateQueries({ queryKey: ["bank-runs"] });
    client.invalidateQueries({ queryKey: ["bank-register"] });
  };
}

/** Earlier months' items still open at the end of `month` (what the run brings forward). */
export const broughtForwardQuery = (account: string, month: string) => ({
  queryKey: ["bank-register", account, month],
  queryFn: () => api<Register>(`/api/bank/register${query({ account, before: month })}`),
});

const openLinesQuery = (runId: number) => ({
  queryKey: ["bank-lines", runId, "open"],
  queryFn: () => api<Page<BankLine>>(`/api/bank/runs/${runId}/lines${query({ state: "open", page_size: 500 })}`),
});
const flaggedQuery = (runId: number) => ({
  queryKey: ["bank-matches", runId, "flagged"],
  queryFn: () => api<Page<BankMatch>>(`/api/bank/runs/${runId}/matches${query({ flagged: true, page_size: 500 })}`),
});

/** SAP document number and reference, without repeating a reference that is the document number. */
const docAndRef = (l: BankLine) => [...new Set([l.doc_no, lineRef(l)].filter(Boolean))].join(" · ");

export function LinesTable({ lines }: { lines: BankLine[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200">
      <table className="w-full min-w-[620px] text-xs">
        <thead className="bg-slate-50 text-left text-slate-500">
          <tr>
            <th className="px-2.5 py-1.5 font-medium">Side</th>
            <th className="px-2.5 py-1.5 font-medium">Row</th>
            <th className="px-2.5 py-1.5 font-medium">Date</th>
            <th className="px-2.5 py-1.5 font-medium">SAP doc</th>
            <th className="px-2.5 py-1.5 font-medium">Reference</th>
            <th className="px-2.5 py-1.5 font-medium">Description</th>
            <th className="px-2.5 py-1.5 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.id} className="border-t border-slate-100">
              <td className="px-2.5 py-1.5">
                <Badge tone={l.side === "sap" ? "info" : "neutral"}>{l.side === "sap" ? (l.prior ? "SAP (earlier)" : "SAP") : "Bank"}</Badge>
              </td>
              <td className="num px-2.5 py-1.5">{l.excel_row ?? ""}</td>
              <td className="px-2.5 py-1.5 whitespace-nowrap">{l.date}</td>
              <td className="px-2.5 py-1.5">{l.doc_no ?? ""}</td>
              <td className="px-2.5 py-1.5">{lineRef(l)}</td>
              <td className="max-w-[260px] truncate px-2.5 py-1.5" title={lineText(l)}>{lineText(l)}</td>
              <td className="num px-2.5 py-1.5 text-right whitespace-nowrap">{rupees(l.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A decision on an open line, a flagged match or an earlier item. From a run page it goes through the
 * run (`run`); from the register straight to the item (`url`). */
export function ReviewBox({ run, target, review, onNext, url }: { run?: Run; target: string; review: BankReview; onNext?: () => void; url?: string }) {
  const user = useUser();
  const refresh = useRunActions(run?.id);
  const toast = useToast();
  const [decision, setDecision] = useState<string | null>(review?.decision ?? null);
  const [comment, setComment] = useState(review?.comment ?? "");
  const save = useMutation({
    mutationFn: (_then: boolean) => put(url ?? `/api/bank/runs/${run!.id}/reviews/${target}`, { decision, comment }),
    onSuccess: (_r, then) => {
      refresh();
      toast("Decision saved");
      if (then) onNext?.();
    },
  });
  const enabled = (!run || run.state !== "approved") && (can(user, "maker") || can(user, "checker"));
  const dirty = decision !== (review?.decision ?? null) || comment !== (review?.comment ?? "");
  return (
    <section className="space-y-3 rounded-lg border border-slate-200 p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">Review decision</h3>
        {review && <span className="text-xs text-slate-500">{review.by} · {dateTime(review.at)}</span>}
      </div>
      <DecisionPicker value={decision} onChange={setDecision} disabled={!enabled} compact />
      <Textarea value={comment} onChange={(e) => setComment(e.target.value)} disabled={!enabled} aria-label="Comment"
        placeholder="Why this item is open, or what must be fixed" />
      {save.error && <Alert level="error">{save.error.message}</Alert>}
      {enabled && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          {dirty && <span className="mr-auto text-xs text-amber-700">Unsaved changes</span>}
          {onNext ? (
            <>
              <Button variant="secondary" disabled={!dirty} loading={save.isPending && save.variables === false} onClick={() => save.mutate(false)}>Save</Button>
              <Button disabled={!decision} loading={save.isPending && save.variables === true} onClick={() => (dirty ? save.mutate(true) : onNext())}>
                {dirty ? "Save & next" : "Next"} <ChevronRight size={16} />
              </Button>
            </>
          ) : (
            <Button disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(false)}>Save decision</Button>
          )}
        </div>
      )}
    </section>
  );
}

/** One decision for every selected item: the bar that appears when items are ticked. */
export function BulkDecide({ count, onSave, saving, error }: {
  count: number;
  onSave: (decision: string, comment: string) => void;
  saving: boolean;
  error: Error | null;
}) {
  const [decision, setDecision] = useState("Accepted");
  const [comment, setComment] = useState("");
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Decide {number(count)} selected</span>
        <Select value={decision} onChange={(e) => setDecision(e.target.value)} className="w-auto" aria-label="Decision for the selected items">
          <option>Accepted</option>
          <option>Needs fix</option>
        </Select>
        <Input placeholder="Comment for all of them, e.g. salary paid on 5 May" value={comment} onChange={(e) => setComment(e.target.value)} className="min-w-0 flex-1 basis-60" />
        <Button variant="secondary" loading={saving} onClick={() => onSave(decision, comment)}><CheckCircle2 size={16} /> Save for {number(count)}</Button>
      </div>
      {error && <Alert level="error">{error.message}</Alert>}
    </div>
  );
}

const registerHref = (run: Run) => `/bank/register${query({ account: run.account, before: run.month })}`;

function BfLabel({ n, run }: { n: number; run: Run }) {
  const u = periodWord(run);
  return (
    <>Brought forward from earlier {u}s ({number(n)}) · <Link to={registerHref(run)} className="text-brand-700 hover:underline">see the register</Link></>
  );
}

/** Earlier months' items still open at this month's end: a summary here, the detail in the register. */
function BroughtForwardCard({ run }: { run: Run }) {
  const u = periodWord(run);
  const bf = run.brs.brought_forward;
  const c = run.counts;
  const cleared = c.prior_items + (c.prior_bank_items ?? 0);
  const undecided = run.reviews.missing.filter((t) => t.startsWith("item:")).length;
  if (!bf) return null;
  const total = bf.sap.lines + bf.bank.lines;
  const ages = new Map<string, number>();
  for (const side of [bf.sap, bf.bank]) for (const a of side.by_age) ages.set(a.age, (ages.get(a.age) ?? 0) + a.lines);
  return (
    <Card>
      <CardHeader
        title={`Brought forward from earlier ${u}s`}
        description={`Items from earlier ${u}s still open at this ${u}'s end. They are part of this BRS; their detail and decisions live in the open items register.`}
        action={<LinkButton to={registerHref(run)} variant="secondary" size="sm"><History size={14} /> Open register</LinkButton>}
      />
      {total === 0 && cleared === 0 ? (
        <p className="px-4 pb-4 text-sm text-slate-500">Nothing from earlier {u}s is open.</p>
      ) : (
        <div className="grid grid-cols-2 gap-3 px-4 pb-4 text-sm lg:grid-cols-4">
          <div><div className="text-xs text-slate-500">In SAP, not in the bank</div><div className="num font-semibold">{number(bf.sap.lines)} · {rupees(bf.sap.amount)}</div></div>
          <div><div className="text-xs text-slate-500">In the bank, not in SAP</div><div className="num font-semibold">{number(bf.bank.lines)} · {rupees(bf.bank.amount)}</div></div>
          <div><div className="text-xs text-slate-500">Cleared this {u}</div><div className="num font-semibold text-emerald-700">{number(cleared)}</div></div>
          <div><div className="text-xs text-slate-500">Still need a decision</div><div className={cn("num font-semibold", undecided ? "text-amber-700" : "text-emerald-700")}>{undecided ? number(undecided) : "none"}</div></div>
          {ages.size > 0 && (
            <div className="col-span-2 flex flex-wrap gap-1.5 lg:col-span-4">
              {[...ages].map(([age, n]) => <Badge key={age} tone={age === "over 90 days" ? "warn" : "neutral"}>{age}: {number(n)}</Badge>)}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

/** Re-run this and the later months, or delete the latest draft: for makers, drafts only. */
function RunAdmin({ run }: { run: Run }) {
  const u = periodWord(run);
  const user = useUser();
  const navigate = useNavigate();
  const refresh = useRunActions();
  const toast = useToast();
  const runs = useQuery({ queryKey: ["bank-runs"], queryFn: () => api<BankRunListItem[]>("/api/bank/runs") });
  const [asking, setAsking] = useState<"rebuild" | "delete" | null>(null);
  const [reason, setReason] = useState("");
  const later = (runs.data ?? []).filter((x) => x.account === run.account && x.month > run.month);
  const rebuild = useMutation({
    mutationFn: () => post<{ runs: BankRunListItem[] }>(`/api/bank/runs/${run.id}/rebuild`, {}),
    onSuccess: (r) => {
      refresh();
      toast(`Re-ran ${r.runs.length} ${u}${r.runs.length === 1 ? "" : "s"}; decisions kept`);
      navigate(`/bank/runs/${r.runs[0].id}`);
    },
  });
  const remove = useMutation({
    mutationFn: () => post(`/api/bank/runs/${run.id}/delete`, { reason }),
    onSuccess: () => {
      refresh();
      toast("Draft deleted");
      navigate("/bank");
    },
  });
  if (!isDraftMaker(run, user)) return null;
  const laterLocked = later.some((x) => x.state !== "draft");
  return (
    <>
      <Button variant="secondary" disabled={laterLocked} title={laterLocked ? `A later ${u} is submitted or approved` : undefined} onClick={() => setAsking("rebuild")}>
        <RotateCcw size={16} /> Re-run from this {u}
      </Button>
      {later.length === 0 && (
        <Button variant="danger" onClick={() => setAsking("delete")}><Trash2 size={16} /> Delete draft</Button>
      )}
      {asking && (
        <Drawer title={asking === "rebuild" ? `Re-run from this ${u}` : "Delete this draft"} subtitle={`${run.account} · ${periodName(run)}`} onClose={() => setAsking(null)}>
          {asking === "rebuild" ? (
            <div className="space-y-3 text-sm">
              <p>
                Runs {monthName(run.month)}{later.length ? ` and the ${later.length} later ${u}${later.length === 1 ? "" : "s"}` : ""} again, in order, with the same files and SAP opening balances and the current matching settings.
              </p>
              <p>Decisions on open items and on flagged matches are kept. Use it after changing the matching settings, or when an earlier {u}'s matches changed and later {u}s should try again.</p>
              {rebuild.error && <Alert level="error">{rebuild.error.message}</Alert>}
              <Button loading={rebuild.isPending} onClick={() => rebuild.mutate()}><RotateCcw size={16} /> Re-run {1 + later.length} {u}{later.length ? "s" : ""}</Button>
            </div>
          ) : (
            <div className="space-y-3 text-sm">
              <p>Deletes this {u}'s run. Its open items leave the register, and earlier items it cleared are open again. The uploaded files stay.</p>
              <Input placeholder="Reason (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
              {remove.error && <Alert level="error">{remove.error.message}</Alert>}
              <Button variant="danger" disabled={reason.trim().length < 5} loading={remove.isPending} onClick={() => remove.mutate()}><Trash2 size={16} /> Delete draft</Button>
            </div>
          )}
        </Drawer>
      )}
    </>
  );
}

function BrsCard({ run }: { run: Run }) {
  const u = periodWord(run);
  const user = useUser();
  const refresh = useRunActions(run.id);
  const toast = useToast();
  const b = run.brs;
  const bf = b.brought_forward;
  const [opening, setOpening] = useState(run.sap_opening_paise === null ? "" : String(run.sap_opening_paise / 100));
  const save = useMutation({
    mutationFn: () => put(`/api/bank/runs/${run.id}/opening`, { sap_opening_rupees: opening.trim() === "" ? null : Number(opening) }),
    onSuccess: () => {
      refresh();
      toast("SAP opening balance saved");
    },
  });
  const editable = isDraftMaker(run, user);
  const Row = ({ label, value, bold, indent, tone }: { label: ReactNode; value: number | null; bold?: boolean; indent?: boolean; tone?: "bad" | "good" }) => (
    <tr className={cn("border-t border-slate-100", bold && "font-semibold")}>
      <td className={cn("py-2 pr-3", indent && "pl-4 text-slate-600")}>{label}</td>
      <td className={cn("num py-2 text-right whitespace-nowrap", tone === "bad" && "text-red-700", tone === "good" && "text-emerald-700")}>
        {value === null ? "—" : rupees(value)}
      </td>
    </tr>
  );
  const Section = ({ children }: { children: ReactNode }) => (
    <tr>
      <td className="pt-4 pb-1 text-xs font-semibold uppercase tracking-wide text-slate-500" colSpan={2}>{children}</td>
    </tr>
  );
  return (
    <Card>
      <CardHeader
        title="Bank Reconciliation Statement"
        description="Bank closing balance, adjusted for open items, must equal the SAP balance."
        action={b.difference === null ? <Badge tone="warn">Opening balance needed</Badge> : b.difference === 0 ? <Badge tone="good"><CheckCircle2 size={12} /> Ties to ₹0.00</Badge> : <Badge tone="bad">Off by {rupees(b.difference)}</Badge>}
      />
      <div className="overflow-x-auto px-4 pb-4">
        <table className="w-full min-w-[420px] text-sm">
          <tbody>
            <Row label="Balance as per bank statement" value={b.bank_closing} bold />
            <Section>Add: in SAP, not yet in the bank</Section>
            {b.open_sap.length === 0 && !bf?.sap.lines && <Row label="None" value={0} indent />}
            {b.open_sap.map((c) => <Row key={c.category} label={`${c.category} (${c.lines})`} value={c.amount} indent />)}
            {!!bf?.sap.lines && <Row label={<BfLabel n={bf.sap.lines} run={run} />} value={bf.sap.amount} indent />}
            <Section>Less: in the bank, not yet in SAP</Section>
            {b.open_bank.length === 0 && !bf?.bank.lines && <Row label="None" value={0} indent />}
            {b.open_bank.map((c) => <Row key={c.category} label={`${c.category} (${c.lines})`} value={-c.amount} indent />)}
            {!!bf?.bank.lines && <Row label={<BfLabel n={bf.bank.lines} run={run} />} value={-bf.bank.amount} indent />}
            <Row label="Rounding inside matched pairs" value={b.match_differences} indent />
            {!!b.earlier_match_differences && <Row label={`Rounding inside matched pairs of earlier ${u}s`} value={b.earlier_match_differences} indent />}
            <tr><td colSpan={2} className="pt-3" /></tr>
            <Row label="Balance as per SAP (from the reconciliation)" value={b.implied_sap_closing} bold />
            <Row label={`Balance as per SAP (opening + ${u}'s movement)`} value={b.sap_closing} bold />
            <tr className={cn("border-t-2", b.difference === null ? "border-slate-200" : b.difference === 0 ? "border-emerald-300 bg-emerald-50/60" : "border-red-300 bg-red-50/60")}>
              <td className="py-2.5 pr-3 pl-2 font-semibold">Difference (must be 0)</td>
              <td className={cn("num py-2.5 pr-2 text-right font-semibold", b.difference === 0 ? "text-emerald-700" : b.difference !== null && "text-red-700")}>
                {b.difference === null ? "—" : rupees(b.difference)}
              </td>
            </tr>
          </tbody>
        </table>
        {!!((b.set_aside?.sap.lines ?? 0) + (b.set_aside?.bank.lines ?? 0)) && (
          <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
            Not in this BRS: {number(b.set_aside!.sap.lines)} SAP lines ({rupees(b.set_aside!.sap.amount)}) and {number(b.set_aside!.bank.lines)} bank lines ({rupees(b.set_aside!.bank.amount)}) set aside by Finance.
            They are still in the SAP and bank balances, so once the SAP opening balance is entered the difference includes them until SAP is corrected.
          </p>
        )}
        <div className={cn("mt-4 rounded-lg p-3 text-sm", run.sap_opening_paise === null && editable ? "border border-amber-200 bg-amber-50" : "bg-slate-50")}>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <label>
              <span className="mb-1 block text-xs font-medium text-slate-700">SAP opening balance (₹)</span>
              <Input type="number" step="0.01" inputMode="decimal" value={opening} onChange={(e) => setOpening(e.target.value)} className="w-48 bg-white"
                disabled={!editable} placeholder="from SAP / last BRS" />
            </label>
            {editable && <Button type="submit" variant="secondary" loading={save.isPending}>Save opening</Button>}
          </form>
          <p className="mt-2 text-xs text-slate-500">
            Opening implied by this reconciliation: <span className="num font-medium text-slate-700">{rupees(b.implied_sap_opening)}</span>. SAP movement this {u}{" "}
            <span className="num">{rupees(b.sap_movement)}</span>. Enter the figure from SAP, not the implied one, so the BRS is a real proof.
          </p>
        </div>
        {save.error && <div className="mt-2"><Alert level="error">{save.error.message}</Alert></div>}
      </div>
    </Card>
  );
}

function OpenItems({ run }: { run: Run }) {
  const u = periodWord(run);
  const user = useUser();
  const refresh = useRunActions(run.id);
  const toast = useToast();
  const lines = useQuery(openLinesQuery(run.id));
  const [sapSel, setSapSel] = useState<BankLine[]>([]);
  const [bankSel, setBankSel] = useState<BankLine[]>([]);
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState<BankLine | null>(null);
  const [show, setShow] = useState<"look" | "all" | "aside">("look");
  const [asideReason, setAsideReason] = useState("");
  const asideLines = useQuery({
    queryKey: ["bank-lines", run.id, "set_aside"],
    queryFn: () => api<Page<BankLine>>(`/api/bank/runs/${run.id}/lines${query({ state: "set_aside", page_size: 500 })}`),
  });
  const setAside = useMutation({
    mutationFn: (back: boolean) => post(`/api/bank/runs/${run.id}/${back ? "bring-back" : "set-aside"}`, { lines: [...sapSel, ...bankSel].map((l) => l.id), reason: asideReason }),
    onSuccess: (_r, back) => {
      toast(back ? `Brought back ${number(sapSel.length + bankSel.length)} lines` : `Set aside ${number(sapSel.length + bankSel.length)} lines; they are no longer in this BRS`);
      setAsideReason("");
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const decideMany = useMutation({
    mutationFn: (groups: { targets: string[]; decision: string; comment: string }[]) =>
      Promise.all(groups.map((g) => put(`/api/bank/runs/${run.id}/reviews`, g))),
    onSuccess: (_r, groups) => {
      toast(`Saved the decision for ${number(groups.reduce((n, g) => n + g.targets.length, 0))} items`);
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const carry = useMutation({
    mutationFn: (undo: boolean) => post(`/api/bank/runs/${run.id}/carry-forward${undo ? "/undo" : ""}`, { lines: [...sapSel, ...bankSel].map((l) => l.id), comment: "" }),
    onSuccess: (_r, undo) => {
      toast(undo ? `${number(sapSel.length + bankSel.length)} lines are back in this week's review` : `Carried ${number(sapSel.length + bankSel.length)} lines forward: they show in next week until cleared`);
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const match = useMutation({
    mutationFn: () => post(`/api/bank/runs/${run.id}/matches`, { gl: sapSel.map((l) => l.id), bank: bankSel.map((l) => l.id), reason }),
    onSuccess: () => {
      toast(`Matched ${sapSel.length + bankSel.length} lines`);
      setReason("");
      setSapSel([]);
      setBankSel([]);
      refresh();
    },
  });
  const cols = useMemo((): ColDef<BankLine>[] => [
    { field: "date", width: 110, headerTooltip: "SAP: Entry Date (the matching date). Bank: book date" },
    { colId: "ref", headerName: "Document / reference", valueGetter: (p) => (p.data ? docAndRef(p.data) : ""), width: 210 },
    { colId: "text", headerName: "Description", valueGetter: (p) => (p.data ? lineText(p.data) : ""), flex: 1, minWidth: 180, tooltipValueGetter: (p) => (p.data ? lineText(p.data) : "") },
    { field: "amount", headerName: "Amount", ...rupeeCol, width: 140 },
    {
      field: "category", headerName: "Why it is open", flex: 1.3, minWidth: 260, tooltipField: "category",
      cellRenderer: (p: { value: string; data?: BankLine }) => (
        <span className="flex h-full items-center gap-2">
          {p.data?.register_id && p.data.prior && <Badge tone="warn">Carried from {p.data.carried_from}</Badge>}
          {p.data?.carry_forward && <Badge tone="info">Carried forward</Badge>}
          <span className="truncate">{p.value}</span>
        </span>
      ),
    },
    {
      colId: "later",
      headerName: "Cleared later",
      valueGetter: (p) => (p.data?.cleared_in ? monthName(p.data.cleared_in.month) : ""),
      cellRenderer: (p: { value: string }) => <span className="flex h-full items-center">{p.value ? <Badge tone="good">{p.value}</Badge> : <span className="text-slate-400">—</span>}</span>,
      width: 150,
    },
    {
      colId: "review",
      headerName: "Decision",
      valueGetter: (p) => p.data?.review?.decision ?? "",
      cellRenderer: (p: { value: string }) => (
        <span className="flex h-full items-center">{p.value ? <Badge>{p.value}</Badge> : <Badge tone="warn">Needed</Badge>}</span>
      ),
      width: 120,
    },
  ], []);
  const items = lines.data?.items ?? [];
  // By default only what still needs someone: lines a later month cleared, or that have a decision, are settled.
  const needsLook = (l: BankLine) => !l.cleared_in && !l.review?.decision && !l.carry_forward;
  const lookCount = items.filter(needsLook).length;
  const aside = asideLines.data?.items ?? [];
  const shown = show === "aside" ? aside : show === "look" ? items.filter(needsLook) : items;
  const sap = shown.filter((l) => l.side === "sap");
  const bank = shown.filter((l) => l.side === "bank");
  const sapSum = sapSel.reduce((s, l) => s + l.amount, 0);
  const bankSum = bankSel.reduce((s, l) => s + l.amount, 0);
  const diff = sapSum - bankSum;
  const maker = isDraftMaker(run, user);
  const decider = run.state !== "approved" && (can(user, "maker") || can(user, "checker"));
  const selected = sapSel.length + bankSel.length;
  const current = open ? (items.find((l) => l.id === open.id) ?? open) : null;
  const clearedUndecided = items.filter((l) => l.cleared_in && !l.review?.decision);
  const acceptCleared = () => {
    const byRun = new Map<number, BankLine[]>();
    for (const l of clearedUndecided) byRun.set(l.cleared_in!.run_id, [...(byRun.get(l.cleared_in!.run_id) ?? []), l]);
    decideMany.mutate([...byRun].map(([runId, group]) => ({
      targets: group.map(reviewTarget), decision: "Accepted",
      comment: `Cleared in ${monthName(group[0].cleared_in!.month)} (run #${runId})`,
    })));
  };

  if (lines.isLoading) return <PageLoader />;
  if (!items.length && !aside.length) return <EmptyState icon={<CheckCircle2 size={22} />} title="Nothing open">Every SAP and bank line is matched.</EmptyState>;
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        This {u}'s lines found on only one side at the {u}'s end. Click a line to see it and record a decision.
        {decider && " Tick several lines to give them one decision."}
        {maker && " To match lines by hand, tick lines on both sides whose totals agree, give a reason, and press Match."}
      </p>
      <div className="flex flex-wrap items-center gap-2 text-sm" role="radiogroup" aria-label="Which lines to show">
        <span className="text-slate-500">Show</span>
        {([["look", `Needs a look (${number(lookCount)})`], ["all", `All open at ${u}-end (${number(items.length)})`],
          ...(aside.length ? [["aside", `Set aside (${number(aside.length)})`] as const] : [])] as const).map(([value, label]) => (
          <button key={value} type="button" role="radio" aria-checked={show === value}
            onClick={() => { setShow(value); setSapSel([]); setBankSel([]); }}
            className={cn("rounded-full border px-3 py-1", show === value ? "border-brand-600 bg-brand-50 font-medium text-brand-700" : "border-slate-300 text-slate-600 hover:bg-slate-50")}>
            {label}
          </button>
        ))}
        {show === "look" && items.length > lookCount && (
          <span className="text-xs text-slate-500">{number(items.length - lookCount)} hidden: cleared by a later {u}, already decided or carried forward</span>
        )}
      </div>
      {clearedUndecided.length > 0 && decider && (
        <Alert level="info" title={`${number(clearedUndecided.length)} of these lines were cleared by a later ${u}`}>
          <div className="flex flex-wrap items-center gap-3">
            <span>They were open at this {u}'s end and settled later (see "Cleared later"), for example salary paid early the next {u}.</span>
            <Button size="sm" variant="secondary" loading={decideMany.isPending} onClick={acceptCleared}>
              <CheckCircle2 size={14} /> Accept them, noting the {u} that cleared each
            </Button>
          </div>
        </Alert>
      )}
      {show === "aside" && (
        <p className="text-xs text-slate-500">Set aside by hand or by a rule in Matching settings: not in this {u}'s BRS and not carried to later {u}s. Tick lines and press Bring back to put them back.</p>
      )}
      {show === "look" && lookCount === 0 ? (
        <EmptyState icon={<CheckCircle2 size={22} />} title="Nothing needs a look">
          Every line open at the {u}'s end was cleared by a later {u} or has a decision. Choose "All open at {u}-end" to see them.
        </EmptyState>
      ) : (<>
      <div>
        <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold">
          In SAP, not yet in the bank <Badge tone="neutral">{number(sap.length)}</Badge> <Hint text={TERMS.openItem} />
        </h3>
        <Grid rows={sap} columns={cols} getRowId={(l) => l.id} onRowClick={setOpen} onSelect={decider ? setSapSel : undefined} height={360} emptyText="No open SAP lines" />
      </div>
      <div>
        <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold">
          In the bank, not yet in SAP <Badge tone="neutral">{number(bank.length)}</Badge>
        </h3>
        <Grid rows={bank} columns={cols} getRowId={(l) => l.id} onRowClick={setOpen} onSelect={decider ? setBankSel : undefined} height={360} emptyText="No open bank lines" />
      </div>
      </>)}
      {decider && selected > 0 && (
        <div className="sticky bottom-4 z-10 space-y-3 rounded-xl border border-slate-300 bg-white p-3 shadow-lg">
          {show !== "aside" && (
            <BulkDecide count={selected} saving={decideMany.isPending} error={decideMany.error}
              onSave={(decision, comment) => decideMany.mutate([{ targets: [...sapSel, ...bankSel].map(reviewTarget), decision, comment }])} />
          )}
          {maker && (
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-sm first:border-0 first:pt-0">
              <span className="font-medium">{show === "aside" ? "Bring back" : "Set aside"} {number(selected)} selected</span>
              <Input placeholder={show === "aside" ? "Why they belong in the reco again" : "Why they are not needed, e.g. March cut-over entry"} value={asideReason}
                onChange={(e) => setAsideReason(e.target.value)} className="min-w-0 flex-1 basis-60" />
              <Button variant="secondary" disabled={asideReason.trim().length < 5} loading={setAside.isPending} onClick={() => setAside.mutate(show === "aside")}>
                {show === "aside" ? "Bring back" : "Set aside"} {number(selected)}
              </Button>
              {setAside.error && <Alert level="error" className="w-full">{setAside.error.message}</Alert>}
            </div>
          )}
          {maker && show !== "aside" && run.weekly && (() => {
            const own = [...sapSel, ...bankSel].filter((l) => !l.prior);
            const undo = own.length > 0 && own.every((l) => l.carry_forward);
            return own.length === sapSel.length + bankSel.length ? (
              <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-sm">
                <span className="text-slate-600">{undo ? "Bring them back into this week's review" : "Still outstanding? Carry them to next week now: no decision needed this week, they stay in this week's BRS."}</span>
                <Button variant="secondary" loading={carry.isPending} onClick={() => carry.mutate(undo)}>
                  <ChevronRight size={16} /> {undo ? "Undo carry forward" : `Carry forward ${number(own.length)} to next week`}
                </Button>
                {carry.error && <Alert level="error" className="w-full">{carry.error.message}</Alert>}
              </div>
            ) : null;
          })()}
          {maker && show !== "aside" && (
          <div className="num flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-slate-100 pt-3 text-sm">
            <span>SAP <b>{rupees(sapSum)}</b> <span className="text-slate-500">({sapSel.length})</span></span>
            <span>Bank <b>{rupees(bankSum)}</b> <span className="text-slate-500">({bankSel.length})</span></span>
            <span className={cn("font-medium", diff === 0 ? "text-emerald-700" : "text-red-700")}>
              Difference {rupees(diff)} {diff === 0 && <CheckCircle2 size={14} className="inline" />}
            </span>
            <Input placeholder="Reason for the manual match (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} className="min-w-0 flex-1 basis-60" />
            <Button disabled={reason.trim().length < 5} loading={match.isPending} onClick={() => match.mutate()}>
              <Link2 size={16} /> Match {selected} lines
            </Button>
          </div>
          )}
          {match.error && <Alert level="error" className="mt-2">{match.error.message}</Alert>}
        </div>
      )}
      {current && (
        <Drawer subtitle={current.side === "sap" ? "In SAP, not in the bank" : "In the bank, not in SAP"} title={rupees(current.amount)} onClose={() => setOpen(null)}>
          <LineDetail line={current} />
          <ReviewBox key={current.id} run={run} target={reviewTarget(current)} review={current.review} />
        </Drawer>
      )}
    </div>
  );
}

export function LineDetail({ line }: { line: BankLine }) {
  return (
    <div className="space-y-3">
      <LinesTable lines={[line]} />
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[160px_1fr]">
        <dt className="text-slate-500">Why it is open</dt><dd className="mb-2 font-medium sm:mb-0">{line.category}</dd>
        {line.side === "sap" && line.posting_date && (
          <><dt className="text-slate-500">SAP dates</dt><dd className="mb-2 sm:mb-0">Entry {line.entry_date || "—"} (matched on) · posting {line.posting_date}</dd></>
        )}
        {line.proposed_entry && (<><dt className="text-slate-500">Suggested SAP entry</dt><dd className="mb-2 sm:mb-0">{line.proposed_entry}</dd></>)}
        {line.carried_from && (<><dt className="text-slate-500">Carried from</dt><dd>{line.carried_from}</dd></>)}
        {line.cleared_in && (<><dt className="text-slate-500">Cleared later</dt><dd><Link to={`/bank/runs/${line.cleared_in.run_id}`} className="text-brand-700 hover:underline">{monthName(line.cleared_in.month)} (run #{line.cleared_in.run_id})</Link>{line.cleared_in.level ? ` · ${levelLabel(line.cleared_in.level)}` : ""}</dd></>)}
      </dl>
    </div>
  );
}

/** Every open item and flagged match that still needs a decision, one after another in a side panel. */
function ReviewQueue({ run, targets, onClose }: { run: Run; targets: string[]; onClose: () => void }) {
  const [queue] = useState(targets); // fixed when the review starts, so saving does not reshuffle it
  const [index, setIndex] = useState(0);
  const toast = useToast();
  const lines = useQuery(openLinesQuery(run.id));
  const flagged = useQuery(flaggedQuery(run.id));
  const register = useQuery({ ...broughtForwardQuery(run.account, run.month), enabled: queue.some((t) => t.startsWith("item:")) });
  const target = queue[index];
  const [kind, id] = target.split(":");
  const item = kind === "item" ? register.data?.items.find((i) => String(i.id) === id) : undefined;
  const line = kind === "line" ? lines.data?.items.find((l) => l.id === id) : item ? itemLine(item) : undefined;
  const match = kind === "match" ? flagged.data?.items.find((m) => String(m.match_no) === id) : undefined;
  const last = index === queue.length - 1;
  const next = () => {
    if (last) {
      toast("That was the last one. Every item has a decision.");
      onClose();
    } else setIndex(index + 1);
  };
  return (
    <Drawer
      subtitle={`Review ${index + 1} of ${queue.length} · ${kind === "match" ? "Match to confirm" : `${line?.side === "sap" ? "In SAP, not in the bank" : "In the bank, not in SAP"}${item ? ` · brought forward from ${monthName(item.origin_month)}` : ""}`}`}
      title={line ? rupees(line.amount) : match ? `Match #${match.match_no}` : "…"}
      onClose={onClose}
      headerExtra={
        <span className="mr-1 flex items-center gap-1 text-xs text-slate-500">
          <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={index === 0} onClick={() => setIndex(index - 1)} aria-label="Previous item">
            <ChevronLeft size={16} />
          </button>
          <span className="num">{index + 1} / {queue.length}</span>
          <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={last} onClick={() => setIndex(index + 1)} aria-label="Next item">
            <ChevronRight size={16} />
          </button>
        </span>
      }
    >
      {line ? <LineDetail line={line} /> : match ? <MatchCard run={run} m={match} /> : lines.isLoading || flagged.isLoading || register.isLoading ? <PageLoader /> : (
        <Alert level="info">This item is no longer open (it was matched or unmatched meanwhile).</Alert>
      )}
      {(line || match) && <ReviewBox key={target} run={run} target={target} review={(line ?? match)!.review} onNext={next} />}
    </Drawer>
  );
}

function MatchCard({ run, m, onUnmatched }: { run: Run; m: BankMatch; onUnmatched?: () => void }) {
  const user = useUser();
  const refresh = useRunActions(run.id);
  const toast = useToast();
  const [reason, setReason] = useState("");
  const unmatch = useMutation({
    mutationFn: () => post(`/api/bank/runs/${run.id}/matches/${m.match_no}/unmatch`, { reason }),
    onSuccess: () => {
      toast(`Match #${m.match_no} broken; its lines are open again`);
      refresh();
      onUnmatched?.();
    },
  });
  return (
    <div className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone="info">{levelLabel(m.level)}</Badge>
        {m.flags.map((f) => <Badge key={f} tone="warn">{f}</Badge>)}
        <span className="text-slate-600">{m.reason}</span>
        {m.manual_by && <span className="text-xs text-slate-500">by {m.manual_by}</span>}
      </div>
      <LinesTable lines={m.lines} />
      {m.diff !== 0 && (
        <p className="num text-xs text-slate-600">
          SAP {rupees(m.gl_amount)} vs bank {rupees(m.bank_amount)}: difference <b className="text-amber-700">{rupees(m.diff)}</b>
        </p>
      )}
      {isDraftMaker(run, user) && (
        <div className="flex flex-wrap items-center gap-2">
          <Input placeholder="Reason to break this match" value={reason} onChange={(e) => setReason(e.target.value)} className="min-w-0 flex-1 basis-60" />
          <Button variant="danger" disabled={reason.trim().length < 5} loading={unmatch.isPending} onClick={() => unmatch.mutate()}>
            <Unlink size={16} /> Unmatch
          </Button>
          {unmatch.error && <Alert level="error" className="w-full">{unmatch.error.message}</Alert>}
        </div>
      )}
    </div>
  );
}

/** What a match was flagged for, in a few words (used to filter and approve one kind at a time). */
const flagKind = (flag: string) =>
  flag.includes("days apart") ? "Date gap"
    : flag.startsWith("rounding") ? "Rounding"
      : flag.includes("amount only") ? "Amount only"
        : flag.includes("text only") ? "Text only"
          : flag === "manual" ? "Matched by hand" : "Other";

const sideSummary = (lines: BankLine[]) => {
  if (!lines.length) return "—";
  if (lines.length > 1) return `${lines.length} lines · ${rupees(lines.reduce((t, l) => t + l.amount, 0))}`;
  const l = lines[0];
  return [l.date, l.side === "sap" ? l.doc_no : lineRef(l)].filter(Boolean).join(" · ");
};

/** Flagged matches as one compact table: filter by why they were flagged, approve many at once, open one
 * for the full detail. */
function Flagged({ run }: { run: Run }) {
  const user = useUser();
  const toast = useToast();
  const refresh = useRunActions(run.id);
  const matches = useQuery(flaggedQuery(run.id));
  const [show, setShow] = useState<"undecided" | "all">("undecided");
  const [kind, setKind] = useState<string | null>(null);
  const [sel, setSel] = useState<BankMatch[]>([]);
  const [openNo, setOpenNo] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const decider = run.state !== "approved" && (can(user, "maker") || can(user, "checker"));
  const decideMany = useMutation({
    mutationFn: (body: { targets: string[]; decision: string; comment: string }) => put(`/api/bank/runs/${run.id}/reviews`, body),
    onSuccess: (_r, body) => {
      toast(`Saved the decision for ${number(body.targets.length)} matches`);
      setSel([]);
      setConfirming(false);
      refresh();
    },
  });
  const cols = useMemo((): ColDef<BankMatch>[] => [
    { field: "match_no", headerName: "#", width: 80 },
    { colId: "rule", headerName: "Rule", valueGetter: (p) => (p.data ? levelLabel(p.data.level) : ""), width: 210, tooltipValueGetter: (p) => p.data?.reason ?? "" },
    {
      colId: "why", headerName: "Why flagged", valueGetter: (p) => p.data?.flags.filter((f) => f !== "manual").join(", ") ?? "", width: 210,
      cellRenderer: (p: { data?: BankMatch }) => (
        <span className="flex h-full flex-wrap items-center gap-1">{p.data?.flags.filter((f) => f !== "manual").map((f) => <Badge key={f} tone="warn">{f}</Badge>)}</span>
      ),
    },
    { colId: "sap", headerName: "SAP", valueGetter: (p) => (p.data ? sideSummary(p.data.lines.filter((l) => l.side === "sap")) : ""), flex: 1, minWidth: 180 },
    { colId: "bank", headerName: "Bank", valueGetter: (p) => (p.data ? sideSummary(p.data.lines.filter((l) => l.side === "bank")) : ""), flex: 1, minWidth: 170 },
    { colId: "amount", headerName: "Amount", valueGetter: (p) => (p.data ? (p.data.gl_amount || p.data.bank_amount) : 0), ...rupeeCol, width: 130 },
    { field: "diff", headerName: "Difference", ...rupeeCol, width: 115 },
    {
      colId: "decision", headerName: "Decision", valueGetter: (p) => p.data?.review?.decision ?? "", width: 115,
      cellRenderer: (p: { value: string }) => <span className="flex h-full items-center">{p.value ? <Badge>{p.value}</Badge> : <Badge tone="warn">Needed</Badge>}</span>,
    },
  ], []);

  if (matches.isLoading) return <PageLoader />;
  const all = matches.data?.items ?? [];
  if (!all.length) return <EmptyState icon={<CheckCircle2 size={22} />} title="Nothing flagged">No matches need a second look.</EmptyState>;
  const undecided = all.filter((m) => !m.review?.decision);
  const base = show === "undecided" ? undecided : all;
  const kinds = new Map<string, number>();
  for (const m of base) for (const k of new Set(m.flags.map(flagKind))) kinds.set(k, (kinds.get(k) ?? 0) + 1);
  const rows = kind ? base.filter((m) => m.flags.some((f) => flagKind(f) === kind)) : base;
  const acceptable = rows.filter((m) => !m.review?.decision);
  const index = rows.findIndex((m) => m.match_no === openNo);
  const current = index >= 0 ? rows[index] : all.find((m) => m.match_no === openNo);
  const chip = (active: boolean) => cn("rounded-full border px-3 py-1 text-sm", active ? "border-brand-600 bg-brand-50 font-medium text-brand-700" : "border-slate-300 text-slate-600 hover:bg-slate-50");

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        The Hub matched these, but with a date gap, a small rounding difference or weaker evidence. Check them in the list, open one for the full detail,
        {decider ? " and approve them together." : " and see each decision."}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-slate-500">Show</span>
        <button type="button" className={chip(show === "undecided")} onClick={() => { setShow("undecided"); setKind(null); setSel([]); }}>Not decided yet ({number(undecided.length)})</button>
        <button type="button" className={chip(show === "all")} onClick={() => { setShow("all"); setKind(null); setSel([]); }}>All flagged ({number(all.length)})</button>
        <span className="mx-1 text-slate-300">|</span>
        <button type="button" className={chip(kind === null)} onClick={() => { setKind(null); setSel([]); }}>Every kind</button>
        {[...kinds].map(([k, n]) => (
          <button key={k} type="button" className={chip(kind === k)} onClick={() => { setKind(k); setSel([]); }}>{k} ({number(n)})</button>
        ))}
      </div>

      {decider && acceptable.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm">
          {confirming ? (
            <>
              <span>Accept {number(acceptable.length)} {kind ? `"${kind}" ` : ""}matches, each with the comment "Checked in the list"?</span>
              <Button size="sm" loading={decideMany.isPending}
                onClick={() => decideMany.mutate({ targets: acceptable.map((m) => `match:${m.match_no}`), decision: "Accepted", comment: `Checked in the list${kind ? `: ${kind.toLowerCase()}` : ""}` })}>
                <CheckCircle2 size={14} /> Yes, accept {number(acceptable.length)}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button>
            </>
          ) : (
            <>
              <span className="text-slate-600">Checked them all?</span>
              <Button size="sm" variant="secondary" onClick={() => setConfirming(true)}><CheckCircle2 size={14} /> Accept all shown ({number(acceptable.length)})</Button>
              <span className="text-xs text-slate-500">or tick some rows to give them another decision</span>
            </>
          )}
          {decideMany.error && !sel.length && <Alert level="error" className="w-full">{decideMany.error.message}</Alert>}
        </div>
      )}

      {rows.length === 0 ? (
        <EmptyState icon={<CheckCircle2 size={22} />} title="Every flagged match has a decision">Choose "All flagged" to see them again.</EmptyState>
      ) : (
        <Grid rows={rows} columns={cols} getRowId={(m) => String(m.match_no)} onRowClick={(m) => setOpenNo(m.match_no)}
          onSelect={decider ? setSel : undefined} height={Math.min(560, 56 + rows.length * 42)} emptyText="Nothing flagged" />
      )}

      {decider && sel.length > 0 && (
        <div className="sticky bottom-4 z-10 rounded-xl border border-slate-300 bg-white p-3 shadow-lg">
          <BulkDecide count={sel.length} saving={decideMany.isPending} error={decideMany.error}
            onSave={(decision, comment) => decideMany.mutate({ targets: sel.map((m) => `match:${m.match_no}`), decision, comment })} />
        </div>
      )}

      {current && (
        <Drawer
          subtitle={index >= 0 ? `Match ${index + 1} of ${rows.length}` : "Match to confirm"}
          title={`Match #${current.match_no}`}
          onClose={() => setOpenNo(null)}
          headerExtra={index >= 0 ? (
            <span className="mr-1 flex items-center gap-1 text-xs text-slate-500">
              <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={index === 0} onClick={() => setOpenNo(rows[index - 1].match_no)} aria-label="Previous match"><ChevronLeft size={16} /></button>
              <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={index === rows.length - 1} onClick={() => setOpenNo(rows[index + 1].match_no)} aria-label="Next match"><ChevronRight size={16} /></button>
            </span>
          ) : undefined}
        >
          <MatchCard run={run} m={current} onUnmatched={() => setOpenNo(null)} />
          <ReviewBox key={current.match_no} run={run} target={`match:${current.match_no}`} review={current.review}
            onNext={index >= 0 && index < rows.length - 1 ? () => setOpenNo(rows[index + 1].match_no) : undefined} />
        </Drawer>
      )}
    </div>
  );
}

function AllMatches({ run }: { run: Run }) {
  const [level, setLevel] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<BankMatch | null>(null);
  const params = { level: level || undefined, q: search.trim(), page, page_size: 200 };
  const matches = useQuery({
    queryKey: ["bank-matches", run.id, params],
    queryFn: () => api<Page<BankMatch>>(`/api/bank/runs/${run.id}/matches${query(params)}`),
    placeholderData: keepPreviousData,
  });
  const cols = useMemo((): ColDef<BankMatch>[] => [
    { field: "match_no", headerName: "#", width: 80 },
    { field: "level", headerName: "Matched by", valueFormatter: (p) => levelLabel(p.value), width: 230 },
    { field: "reason", headerName: "Details", flex: 1, minWidth: 220 },
    { colId: "lines", headerName: "Lines (SAP / bank)", valueGetter: (p) => p.data ? `${p.data.lines.filter((l) => l.side === "sap").length} / ${p.data.lines.filter((l) => l.side === "bank").length}` : "", width: 130 },
    { field: "gl_amount", headerName: "SAP amount", ...rupeeCol, width: 150 },
    { field: "bank_amount", headerName: "Bank amount", ...rupeeCol, width: 150 },
    { colId: "flags", headerName: "To check", valueGetter: (p) => p.data?.flags.join(", ") ?? "", width: 160 },
  ], []);
  const total = matches.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / 200));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Select value={level} onChange={(e) => { setLevel(e.target.value); setPage(1); }} className="w-auto" aria-label="Match level">
          <option value="">All ways of matching</option>
          {run.summary.levels.map((l) => <option key={l.level} value={l.level}>{levelLabel(l.level)} ({number(l.matches)})</option>)}
        </Select>
        <div className="relative w-full sm:w-72">
          <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <Input type="search" placeholder="Search document, reference, party" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} className="pl-9" aria-label="Search matches" />
        </div>
        <span className="ml-auto flex items-center gap-3">
          <span className="num text-xs text-slate-500">{number(total)} matches</span>
          <Pager page={page} pages={pages} onPage={setPage} />
        </span>
      </div>
      <Grid rows={matches.data?.items ?? []} columns={cols} getRowId={(m) => String(m.match_no)} onRowClick={setOpen} emptyText="No matches found" />
      {open && (
        <Drawer subtitle="Match" title={`#${open.match_no}`} onClose={() => setOpen(null)}>
          <MatchCard run={run} m={open} onUnmatched={() => setOpen(null)} />
        </Drawer>
      )}
    </div>
  );
}

function Proposed({ run }: { run: Run }) {
  const lines = useQuery({
    queryKey: ["bank-lines", run.id, "proposed"],
    queryFn: () => api<Page<BankLine>>(`/api/bank/runs/${run.id}/lines${query({ state: "open", side: "bank", page_size: 500 })}`),
  });
  const rows = (lines.data?.items ?? []).filter((l) => l.proposed_entry);
  if (lines.isLoading) return <PageLoader />;
  if (!rows.length) return <EmptyState icon={<CheckCircle2 size={22} />} title="No entries to propose">Nothing in the bank is missing from SAP.</EmptyState>;
  return (
    <div className="space-y-3">
      <Alert level="info">Suggestions only. Someone in Finance posts the entry in SAP after review; the Hub never posts to SAP.</Alert>
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500">
            <tr>
              <th className="px-3 py-2 font-medium">Date</th>
              <th className="px-3 py-2 font-medium">Bank line</th>
              <th className="px-3 py-2 text-right font-medium">Amount</th>
              <th className="px-3 py-2 font-medium">What it is</th>
              <th className="px-3 py-2 font-medium">Suggested SAP entry</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.id} className="border-t border-slate-100 align-top">
                <td className="px-3 py-2 whitespace-nowrap">{l.date}</td>
                <td className="px-3 py-2">{l.description} <span className="block text-xs text-slate-500">{l.reference}</span></td>
                <td className="num px-3 py-2 text-right whitespace-nowrap">{rupees(l.amount)}</td>
                <td className="px-3 py-2">{l.category}</td>
                <td className="px-3 py-2 font-medium text-slate-800">{l.proposed_entry}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

/** The single next action on this run, for whoever is looking at it. */
function RunNextStep({ run, onReview }: { run: Run; onReview: () => void }) {
  const u = periodWord(run);
  const user = useUser();
  const pending = run.reviews.needed - run.reviews.done;
  if (run.state === "approved")
    return <NextStep tone="done" title="Approved and locked">Approved by {run.approved_by} on {dateTime(run.approved_at)}. Download the BRS for the file.</NextStep>;
  if (run.state === "submitted")
    return can(user, "checker") ? (
      <NextStep tone="todo" title="Waiting for your approval" action={<Button onClick={() => scrollTo("signoff")}><CheckCircle2 size={16} /> Check and approve</Button>}>
        Submitted by {run.submitted_by}. Look through the decisions and the BRS, then approve or send it back with a comment.
      </NextStep>
    ) : (
      <NextStep tone="wait" title="Waiting for the checker">Submitted by {run.submitted_by} on {dateTime(run.submitted_at)}. Nothing to do until a checker approves it.</NextStep>
    );
  if (!can(user, "maker") && !can(user, "checker"))
    return <NextStep tone="wait" title="Being prepared">A maker is preparing this reconciliation.</NextStep>;
  if (pending > 0)
    return (
      <NextStep tone="todo" title={`${pending} item${pending === 1 ? "" : "s"} need${pending === 1 ? "s" : ""} your decision`}
        action={<Button onClick={onReview}><ListChecks size={16} /> Start review</Button>}>
        {(() => {
          const missing = run.reviews.missing;
          const lines = missing.filter((t) => t.startsWith("line:")).length;
          const matches = missing.filter((t) => t.startsWith("match:")).length;
          const earlier = missing.filter((t) => t.startsWith("item:")).length;
          const parts = [
            lines && `${number(lines)} of this ${u}'s lines are on one side only`,
            matches && `${number(matches)} matches need a second look`,
            earlier && `${number(earlier)} items brought forward from earlier ${u}s have no decision yet (decided once, they stay decided)`,
          ].filter(Boolean);
          return `${parts.join(", ")}. Go through them one by one and mark each Accepted or Needs fix.`;
        })()}
      </NextStep>
    );
  if (run.sap_opening_paise === null)
    return (
      <NextStep tone="todo" title="Enter the SAP opening balance" action={<Button onClick={() => scrollTo("brs")}>Go to the BRS</Button>}>
        Every item has a decision. The BRS needs the SAP opening balance of the bank GLs to prove it ties to ₹0.
      </NextStep>
    );
  if (!run.controls_ok)
    return <NextStep tone="todo" title="Control checks do not tie">Check the uploaded files: a total or row count does not add up, so this run cannot be submitted.</NextStep>;
  return can(user, "maker") ? (
    <NextStep tone="done" title="Ready to submit for approval" action={<Button onClick={() => scrollTo("signoff")}><Send size={16} /> Submit</Button>}>
      Every item has a decision and the BRS ties. Add a note for the checker if you like, then submit.
    </NextStep>
  ) : (
    <NextStep tone="wait" title="Ready for the maker to submit">Every item has a decision. The maker submits it for your approval next.</NextStep>
  );
}

function MatchingBreakdown({ run }: { run: Run }) {
  const total = run.summary.levels.reduce((n, l) => n + l.lines, 0);
  return (
    <table className="num w-full text-sm">
      <tbody>
        {run.summary.levels.map((l) => (
          <tr key={l.level} className="border-t border-slate-100 first:border-0">
            <td className="px-4 py-2">
              <span className="inline-flex items-center gap-1">{levelLabel(l.level)} <Hint text={levelHint(l.level)} /></span>
            </td>
            <td className="hidden w-40 px-2 py-2 sm:table-cell">
              <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full rounded-full bg-sky-500" style={{ width: `${Math.max(2, (l.lines / Math.max(total, 1)) * 100)}%` }} />
              </div>
            </td>
            <td className="px-4 py-2 text-right font-medium whitespace-nowrap">{number(l.matches)} <span className="font-normal text-slate-500">matches</span></td>
            <td className="px-4 py-2 text-right whitespace-nowrap text-slate-500">{number(l.lines)} lines</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function BankRunPage() {
  const id = Number(useParams().id);
  const client = useQueryClient();
  const [tab, setTab] = useState<"open" | "flagged" | "matches" | "proposed">("open");
  const [reviewing, setReviewing] = useState<string[] | null>(null);
  const run = useQuery({
    queryKey: ["bank-run", id], queryFn: () => api<Run>(`/api/bank/runs/${id}`),
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 3,
  });
  if (run.isLoading) return <PageLoader />;
  // A run that was re-run has a new number: send old links and open pages to it.
  if (run.error instanceof ApiError && run.error.replacedBy) return <Navigate to={`/bank/runs/${run.error.replacedBy}`} replace />;
  if (!run.data)
    return (
      <div className="space-y-5">
        <PageHeader title="Bank reconciliation not found" crumbs={[{ label: "Bank reco", to: "/bank" }, { label: `Run #${id}` }]} />
        <Alert level="error">{run.error?.message ?? "Run not found"}</Alert>
      </div>
    );
  const r = run.data;
  const c = r.counts;
  const earlier = c.prior_items + (c.prior_bank_items ?? 0);
  const pct = (a: number, b: number) => `${((a / Math.max(b, 1)) * 100).toFixed(1)}%`;
  const title = `${r.account} · ${periodName(r)}`;
  const pendingReviews = r.reviews.needed - r.reviews.done;
  const errors = r.problems.filter((p) => p.level === "error");
  // Notes about carrying open items forward change what the run means, so they sit at the top.
  const isCarry = (m: string) => /carried|brought forward|No run for|No earlier run/.test(m);
  const carry = r.problems.filter((p) => p.level !== "error" && isCarry(p.message));
  const notes = r.problems.filter((p) => p.level !== "error" && !isCarry(p.message));
  const diff = r.brs.difference;

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Bank reco", to: "/bank" }, { label: title }]}
        title={title}
        tabTitle={`Bank reco ${title}`}
        badge={<StateBadge state={r.state} />}
        description={
          <>
            SAP bank GL compared with the {r.bank.toUpperCase()} bank statement · run #{r.id}
            {r.prior_run_id && (
              <>
                {" "}· previous {periodWord(r)}{" "}
                <Link to={`/bank/runs/${r.prior_run_id}`} className="text-brand-700 hover:underline">run #{r.prior_run_id}</Link>
              </>
            )}
          </>
        }
        actions={
          <>
            <RunAdmin run={r} />
            <AnchorButton href={`/api/bank/runs/${r.id}/excel`}>
              <Download size={16} /> Download BRS (Excel)
            </AnchorButton>
          </>
        }
      />
      {errors.map((p, i) => <Alert key={i} level="error">{p.message}</Alert>)}
      {carry.map((p, i) => <Alert key={`carry-${i}`} level="warning">{p.message}</Alert>)}

      <RunNextStep run={r} onReview={() => setReviewing(r.reviews.missing)} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="SAP lines matched" value={pct(c.sap_matched, c.sap_lines)} sub={`${number(c.sap_matched)} of ${number(c.sap_lines)} this ${periodWord(r)}`}
          progress={{ value: c.sap_matched, max: c.sap_lines }} hint={`This ${periodWord(r)}'s SAP bank GL lines that found their bank statement line.`} />
        <Stat label="Bank lines matched" value={pct(c.bank_matched, c.bank_lines)} sub={`${number(c.bank_matched)} of ${number(c.bank_lines)}${earlier ? ` · ${number(earlier)} earlier items cleared` : ""}`}
          progress={{ value: c.bank_matched, max: c.bank_lines }} hint={`This ${periodWord(r)}'s bank statement lines that found their SAP line. Earlier ${periodWord(r)}s' items cleared now are counted apart.`} />
        <Stat label="Decisions made" value={`${r.reviews.done} / ${r.reviews.needed}`} tone={pendingReviews ? "warn" : "good"}
          sub={pendingReviews ? `${pendingReviews} still to decide` : "all decided"} progress={{ value: r.reviews.done, max: r.reviews.needed }}
          hint="Every open item and every flagged match needs a person's decision before the run can be submitted." />
        <Stat label="BRS difference" value={diff === null ? "—" : rupees(diff)} tone={diff === null ? "warn" : diff === 0 ? "good" : "bad"}
          sub={diff === null ? "needs the SAP opening balance" : diff === 0 ? "bank and SAP tie" : "bank and SAP do not tie"}
          hint="Bank closing balance, adjusted for open items, minus the SAP balance. Must be ₹0." />
      </div>

      <RunSearch run={r} />

      <Card>
        <Tabs
          label="Work on this run"
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "open", label: `This ${periodWord(r)}'s open items`, count: r.needs_look ?? c.sap_open + c.bank_open, attention: true },
            { value: "flagged", label: "Matches to confirm", count: c.flagged, attention: true },
            { value: "proposed", label: "Suggested SAP entries" },
            { value: "matches", label: "All matches", count: c.matches },
          ]}
        />
        <div className="p-4">
          {tab === "open" && <OpenItems run={r} />}
          {tab === "flagged" && <Flagged run={r} />}
          {tab === "matches" && <AllMatches run={r} />}
          {tab === "proposed" && <Proposed run={r} />}
        </div>
      </Card>

      <BroughtForwardCard run={r} />

      {r.weekly && <RunFiles run={r} />}

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div id="brs" className="scroll-mt-6">
          <BrsCard key={`${r.id}-${r.sap_opening_paise}`} run={r} />
        </div>
        <div id="signoff" className="scroll-mt-6 lg:sticky lg:top-6">
          <SignOff
            run={r}
            apiBase={`/api/bank/runs/${r.id}`}
            onChanged={(updated) => {
              client.setQueryData(["bank-run", r.id], updated);
              client.invalidateQueries({ queryKey: ["bank-runs"] });
            }}
            checks={[
              { label: "Control checks tie", ok: r.controls_ok },
              { label: "SAP opening balance entered", ok: r.sap_opening_paise !== null, hint: r.sap_opening_paise === null ? "Enter it in the BRS so the statement is proved." : undefined },
              {
                label: pendingReviews ? `${pendingReviews} of ${r.reviews.needed} items still need a decision` : `Every item has a decision (${r.reviews.needed})`,
                ok: pendingReviews === 0,
                hint: pendingReviews ? "Press Start review at the top." : undefined,
              },
            ]}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <Fold icon={<Workflow size={18} />} title="How the lines were matched" description="Strongest evidence first: SAP document number, then reference, then amount and date"
          badge={<Badge tone="neutral">{number(c.matches)} matches</Badge>}>
          <MatchingBreakdown run={r} />
        </Fold>
        <ControlsCard controls={r.summary.controls} />
      </div>
      {notes.length > 0 && (
        <Fold icon={<FileWarning size={18} />} title="Notes about the files" description="Things the Hub noticed while reading the uploads; none of them stop the run"
          badge={<Badge tone="warn">{notes.length}</Badge>}>
          <div className="space-y-2 p-4">
            {notes.map((p, i) => <Alert key={i} level="warning">{p.message}</Alert>)}
          </div>
        </Fold>
      )}

      {reviewing && reviewing.length > 0 && <ReviewQueue run={r} targets={reviewing} onClose={() => setReviewing(null)} />}
    </div>
  );
}
