import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { can, useUser } from "../auth";
import { DecisionPicker } from "../components/Decision";
import { Drawer } from "../components/Drawer";
import { useToast } from "../components/toast";
import { Alert, Badge, Button, PageLoader, Textarea, cn } from "../components/ui";
import { api, keyPath, put, type KeyDetail, type KeyRow, type RunState, type SourceRow } from "../lib/api";
import { dateTime, hundredths, rupees } from "../lib/format";

function SideTable({ title, rows }: { title: string; rows: SourceRow[] }) {
  return (
    <div>
      <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        {title} · {rows.length} row{rows.length === 1 ? "" : "s"}
      </h3>
      {rows.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-500">No rows for this key.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[560px] text-xs">
            <thead className="bg-slate-50 text-left text-slate-500">
              <tr>
                <th className="px-2.5 py-1.5 font-medium">Sheet row</th>
                <th className="px-2.5 py-1.5 font-medium">Deal type</th>
                <th className="px-2.5 py-1.5 font-medium">Channel</th>
                <th className="px-2.5 py-1.5 font-medium">Agency</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Net Amount</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Duration</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.excel_row} className="border-t border-slate-100">
                  <td className="num px-2.5 py-1.5">{r.excel_row}</td>
                  <td className="px-2.5 py-1.5">{r.deal_type || r.deal_group}</td>
                  <td className="px-2.5 py-1.5">{r.channel_name || r.channel_id}</td>
                  <td className="px-2.5 py-1.5">{r.agency}</td>
                  <td className="num px-2.5 py-1.5 text-right whitespace-nowrap">
                    {r.bp_filled && <span className="mr-1.5 rounded bg-amber-100 px-1 py-px text-[10px] font-semibold text-amber-800" title="Brand Placement: Net Amount was 0, ER Net Amount used">BP</span>}
                    {rupees(r.net_paise)}
                  </td>
                  <td className="num px-2.5 py-1.5 text-right" title={r.duration_not_counted ? "Not compared: CPM / CPV rows carry impressions or views, not seconds" : undefined}>
                    {r.duration_not_counted ? <span className="text-slate-400">not counted</span> : hundredths(r.duration_x100)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** OBR and EMSIS added up per channel, so the difference shows where it sits. */
function WhereTable({ obr, emsis }: { obr: SourceRow[]; emsis: SourceRow[] }) {
  const byChannel = new Map<string, { obr: number; emsis: number; obrDur: number; emsisDur: number }>();
  const add = (rows: SourceRow[], side: "obr" | "emsis") => {
    for (const r of rows) {
      const name = r.channel_name || r.channel_id || "(no channel)";
      const t = byChannel.get(name) ?? { obr: 0, emsis: 0, obrDur: 0, emsisDur: 0 };
      t[side] += r.net_paise;
      t[side === "obr" ? "obrDur" : "emsisDur"] += r.duration_x100;
      byChannel.set(name, t);
    }
  };
  add(obr, "obr");
  add(emsis, "emsis");
  const rows = [...byChannel.entries()].map(([name, t]) => ({ name, ...t, diff: t.obr - t.emsis, durDiff: t.obrDur - t.emsisDur }));
  rows.sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff));
  const total = rows.reduce((n, r) => n + r.diff, 0);
  const biggest = rows[0];
  const showDuration = rows.some((r) => r.durDiff !== 0);
  return (
    <section className="space-y-2">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold"><Search size={15} className="text-slate-400" /> Where is the difference</h3>
      {biggest && biggest.diff !== 0 && rows.length > 1 && (
        <p className="text-sm text-slate-600">
          Most of it is in <b className="font-medium text-slate-900">{biggest.name}</b> ({rupees(biggest.diff)} of {rupees(total)}).
        </p>
      )}
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="num w-full min-w-[520px] text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2 font-medium">Channel</th>
              <th className="px-3 py-2 text-right font-medium">Bookings (OBR)</th>
              <th className="px-3 py-2 text-right font-medium">Billing (EMSIS)</th>
              <th className="px-3 py-2 text-right font-medium">Difference</th>
              {showDuration && <th className="px-3 py-2 text-right font-medium">Duration diff.</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name} className={cn("border-t border-slate-100", r.diff !== 0 && "bg-red-50/50")}>
                <td className="px-3 py-2">{r.name}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{rupees(r.obr)}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{rupees(r.emsis)}</td>
                <td className={cn("px-3 py-2 text-right font-medium whitespace-nowrap", r.diff !== 0 ? "text-red-700" : "text-slate-400")}>{rupees(r.diff)}</td>
                {showDuration && <td className={cn("px-3 py-2 text-right", r.durDiff !== 0 && "font-medium text-amber-700")}>{hundredths(r.durDiff)}</td>}
              </tr>
            ))}
            <tr className="border-t-2 border-slate-200 font-semibold">
              <td className="px-3 py-2">Total</td>
              <td className="px-3 py-2 text-right whitespace-nowrap">{rupees(rows.reduce((n, r) => n + r.obr, 0))}</td>
              <td className="px-3 py-2 text-right whitespace-nowrap">{rupees(rows.reduce((n, r) => n + r.emsis, 0))}</td>
              <td className={cn("px-3 py-2 text-right whitespace-nowrap", total !== 0 && "text-red-700")}>{rupees(total)}</td>
              {showDuration && <td className="px-3 py-2 text-right">{hundredths(rows.reduce((n, r) => n + r.durDiff, 0))}</td>}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Figure({ label, amount, duration, bad }: { label: string; amount: number | null; duration: number | null; bad?: boolean }) {
  return (
    <div className={cn("rounded-lg border p-3", bad ? "border-red-200 bg-red-50" : "border-slate-200 bg-slate-50")}>
      <div className="text-xs text-slate-500">{label}</div>
      <div className={cn("num mt-0.5 font-semibold whitespace-nowrap", bad && "text-red-700")}>{rupees(amount)}</div>
      <div className="num text-xs text-slate-500">duration {hundredths(duration)}</div>
    </div>
  );
}

export function KeyDrawer({ runId, runState, item, items, onNavigate, onClose }: {
  runId: number;
  runState: RunState;
  item: KeyRow;
  /** Keys in the current list, for previous / next. */
  items: KeyRow[];
  onNavigate: (item: KeyRow) => void;
  onClose: () => void;
}) {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const detail = useQuery({
    queryKey: ["key", runId, item.key],
    queryFn: () => api<KeyDetail>(`/api/revenue/runs/${runId}/keys/${keyPath(item.key)}`),
  });
  const [decision, setDecision] = useState<string | null>(item.review?.decision ?? null);
  const [comment, setComment] = useState(item.review?.comment ?? "");
  useEffect(() => {
    setDecision(item.review?.decision ?? null);
    setComment(item.review?.comment ?? "");
  }, [item.key, item.review]);

  const index = items.findIndex((k) => k.key === item.key);
  const prev = index > 0 ? items[index - 1] : null;
  const next = index >= 0 && index < items.length - 1 ? items[index + 1] : null;

  const save = useMutation({
    mutationFn: (_then: KeyRow | null) => put<KeyRow>(`/api/revenue/runs/${runId}/keys/${keyPath(item.key)}/review`, { decision, comment }),
    onSuccess: (_saved, then) => {
      client.invalidateQueries({ queryKey: ["keys", runId] });
      client.invalidateQueries({ queryKey: ["key", runId, item.key] });
      client.invalidateQueries({ queryKey: ["run", runId] });
      toast(`Review saved for ${item.key}`);
      if (then) onNavigate(then);
    },
  });

  const canReview = runState !== "approved" && (can(user, "maker") || can(user, "checker"));
  const dirty = decision !== (item.review?.decision ?? null) || comment !== (item.review?.comment ?? "");
  const d = detail.data;

  return (
    <Drawer
      subtitle="Release Order & Agreement ID"
      title={
        <>
          {item.key} <Badge>{item.status}</Badge>
        </>
      }
      onClose={onClose}
      headerExtra={
        items.length > 1 && index >= 0 ? (
          <span className="mr-1 flex items-center gap-1 text-xs text-slate-500">
            <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!prev} onClick={() => prev && onNavigate(prev)} aria-label="Previous key" title="Previous key">
              <ChevronLeft size={16} />
            </button>
            <span className="num">
              {index + 1} / {items.length}
            </span>
            <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!next} onClick={() => next && onNavigate(next)} aria-label="Next key" title="Next key">
              <ChevronRight size={16} />
            </button>
          </span>
        ) : null
      }
      footer={
        canReview ? (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {dirty && <span className="mr-auto text-xs text-amber-700">Unsaved changes</span>}
            <Button variant="secondary" disabled={!dirty} loading={save.isPending && save.variables === null} onClick={() => save.mutate(null)}>
              Save
            </Button>
            {next && (
              <Button disabled={!dirty} loading={save.isPending && save.variables !== null} onClick={() => save.mutate(next)}>
                Save &amp; next <ChevronRight size={16} />
              </Button>
            )}
          </div>
        ) : undefined
      }
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Figure label="Bookings (OBR)" amount={item.obr_paise} duration={item.obr_duration_x100} />
        <Figure label="Billing (EMSIS)" amount={item.emsis_paise} duration={item.emsis_duration_x100} />
        <Figure label="Difference" amount={item.gap_paise} duration={item.gap_duration_x100} bad={item.gap_paise !== 0 || item.gap_duration_x100 !== 0} />
      </div>

      {detail.isLoading ? (
        <PageLoader />
      ) : d ? (
        <>
          <WhereTable obr={d.rows.obr} emsis={d.rows.emsis} />
          <details className="group rounded-lg border border-slate-200">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
              <ChevronDown size={16} className="text-slate-400 transition-transform group-open:rotate-180" />
              Show every OBR and EMSIS row ({d.rows.obr.length} + {d.rows.emsis.length})
            </summary>
            <div className="space-y-4 border-t border-slate-100 p-3">
              <SideTable title="OBR rows" rows={d.rows.obr} />
              <SideTable title="EMSIS rows" rows={d.rows.emsis} />
            </div>
          </details>
        </>
      ) : (
        <Alert level="error">Could not load the rows.</Alert>
      )}

      <section className="space-y-3 rounded-lg border border-slate-200 p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold">Review decision</h3>
          {item.review && (
            <p className="text-xs text-slate-500">
              Last saved by {item.review.by} on {dateTime(item.review.at)}
            </p>
          )}
        </div>
        <DecisionPicker value={decision} onChange={setDecision} disabled={!canReview} />
        <Textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          disabled={!canReview}
          placeholder="What explains the difference, or what must be fixed in EMSIS/OBR"
          className="h-24"
          aria-label="Comment"
        />
        {save.error && <Alert level="error">{save.error.message}</Alert>}
        {runState === "approved" && <p className="text-xs text-slate-500">This run is approved and locked.</p>}
      </section>
    </Drawer>
  );
}
