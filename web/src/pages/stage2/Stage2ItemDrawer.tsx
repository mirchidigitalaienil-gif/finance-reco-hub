import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";

import { can, useUser } from "../../auth";
import { DecisionPicker } from "../../components/Decision";
import { Drawer } from "../../components/Drawer";
import { useToast } from "../../components/toast";
import { Alert, Badge, Button, PageLoader, Textarea, cn } from "../../components/ui";
import { api, put, query, type RunState } from "../../lib/api";
import { dateTime, number, rupees } from "../../lib/format";
import {
  PARAM_LABEL,
  IO_FLAG_HINT,
  PARAMS,
  STAGE2_STATUS_HINT,
  STAGE2_TONE,
  codeLabel,
  type Stage2Item,
  type Stage2ItemDetail,
  type Stage2Line,
} from "../../lib/stage2";

function Figure({ label, amount, rows, unit, bad }: { label: string; amount: number | null; rows: number | null; unit: string; bad?: boolean }) {
  return (
    <div className={cn("rounded-lg border p-3", bad ? "border-red-200 bg-red-50" : "border-slate-200 bg-slate-50")}>
      <div className="text-xs text-slate-500">{label}</div>
      <div className={cn("num mt-0.5 font-semibold whitespace-nowrap", bad && "text-red-700")}>{rupees(amount)}</div>
      {rows !== null && <div className="num text-xs text-slate-500">{number(rows)} {unit}</div>}
    </div>
  );
}

function OrdersTable({ orders }: { orders: Stage2ItemDetail["orders"] }) {
  const shown = orders.filter((o) => o.gap_paise !== 0);
  return (
    <section>
      <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">
        Where the difference sits · {number(shown.length)} of {number(orders.length)} orders differ
      </h3>
      {shown.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-500">Every order inside this item agrees.</p>
      ) : (
        <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
          <table className="num w-full min-w-[520px] text-xs">
            <thead className="sticky top-0 bg-slate-50 text-left text-slate-500">
              <tr>
                <th className="px-2.5 py-1.5 font-medium">Order (from SAP header text)</th>
                <th className="px-2.5 py-1.5 text-right font-medium">EMSIS</th>
                <th className="px-2.5 py-1.5 text-right font-medium">SAP</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Difference</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((o) => (
                <tr key={o.order_key} className="border-t border-slate-100">
                  <td className="px-2.5 py-1.5 font-medium">{o.order_key || "No order in header text"}</td>
                  <td className="px-2.5 py-1.5 text-right">{o.emsis_rows ? rupees(o.emsis_paise) : <span className="text-slate-400">—</span>}</td>
                  <td className="px-2.5 py-1.5 text-right">{o.sap_rows ? rupees(o.sap_paise) : <span className="text-slate-400">—</span>}</td>
                  <td className="px-2.5 py-1.5 text-right font-medium text-red-700">{rupees(o.gap_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function LinesTable({ title, total, lines, side }: { title: string; total: number; lines: Stage2Line[]; side: "emsis" | "sap" }) {
  if (!total) return null;
  return (
    <section>
      <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">
        {title} · {number(total)} {side === "emsis" ? "rows" : "lines"}
        {lines.length < total && <span className="font-normal normal-case"> (largest {number(lines.length)} shown)</span>}
      </h3>
      <div className="max-h-80 overflow-auto rounded-lg border border-slate-200">
        <table className="w-full min-w-[640px] text-xs">
          <thead className="sticky top-0 bg-slate-50 text-left text-slate-500">
            {side === "emsis" ? (
              <tr>
                <th className="px-2.5 py-1.5 font-medium">Row</th>
                <th className="px-2.5 py-1.5 font-medium">RO &amp; Agr ID</th>
                <th className="px-2.5 py-1.5 font-medium">Profit Center</th>
                <th className="px-2.5 py-1.5 font-medium">Internal Order</th>
                <th className="px-2.5 py-1.5 font-medium">Agency / advertiser</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Net Amount</th>
              </tr>
            ) : (
              <tr>
                <th className="px-2.5 py-1.5 font-medium">Row</th>
                <th className="px-2.5 py-1.5 font-medium">Type</th>
                <th className="px-2.5 py-1.5 font-medium">Document / header text</th>
                <th className="px-2.5 py-1.5 font-medium">Profit Ctr</th>
                <th className="px-2.5 py-1.5 font-medium">Order</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Revenue</th>
              </tr>
            )}
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.line_id} className="border-t border-slate-100 align-top">
                <td className="num px-2.5 py-1.5">{l.excel_row}</td>
                {side === "emsis" ? (
                  <>
                    <td className="px-2.5 py-1.5 font-medium">{l.key}</td>
                    <td className="px-2.5 py-1.5">{l.profit_center}</td>
                    <td className="px-2.5 py-1.5"><IoCell order={l.internal_order} parent={l.io} flag={l.io_flag} /></td>
                    <td className="max-w-[220px] truncate px-2.5 py-1.5" title={[l.agency, l.advertiser].filter(Boolean).join(" · ")}>
                      {[l.agency, l.advertiser].filter(Boolean).join(" · ")}
                    </td>
                  </>
                ) : (
                  <>
                    <td className="px-2.5 py-1.5">{l.doc_type}</td>
                    <td className="max-w-[260px] px-2.5 py-1.5">
                      <div className="font-medium">{l.document_no}</div>
                      <div className="truncate text-slate-500" title={[l.header_text, l.text].filter(Boolean).join(" · ")}>
                        {[l.header_text, l.text].filter(Boolean).join(" · ")}
                      </div>
                    </td>
                    <td className="px-2.5 py-1.5">{l.profit_center || <span className="text-red-600">blank</span>}</td>
                    <td className="px-2.5 py-1.5"><IoCell order={l.order} parent={l.io} flag={l.io_flag} /></td>
                  </>
                )}
                <td className="num px-2.5 py-1.5 text-right whitespace-nowrap">{rupees(l.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** An order with the Parent IO it rolls up to, and why it needs a look when it does. */
function IoCell({ order, parent, flag }: { order?: string; parent?: string; flag?: string }) {
  if (!order) return <span className="text-slate-400">—</span>;
  return (
    <div>
      <div>{order}</div>
      {parent && parent !== order && <div className="text-xs text-slate-500">→ Parent IO {parent}</div>}
      {flag && <div className="text-xs text-amber-700" title={IO_FLAG_HINT[flag] ?? flag}>{flag}</div>}
    </div>
  );
}

export function Stage2ItemDrawer({ runId, runState, tolerance, item, items, onNavigate, onClose }: {
  runId: number;
  runState: RunState;
  tolerance: number;
  item: Stage2Item;
  /** Items in the current list, for previous / next. */
  items: Stage2Item[];
  onNavigate: (item: Stage2Item) => void;
  onClose: () => void;
}) {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const detail = useQuery({
    queryKey: ["stage2-item", runId, item.param, item.code],
    queryFn: () => api<Stage2ItemDetail>(`/api/revenue/stage2/runs/${runId}/item${query({ param: item.param, code: item.code })}`),
  });
  const [decision, setDecision] = useState<string | null>(item.review?.decision ?? null);
  const [comment, setComment] = useState(item.review?.comment ?? "");
  useEffect(() => {
    setDecision(item.review?.decision ?? null);
    setComment(item.review?.comment ?? "");
  }, [item.param, item.code, item.review]);

  const index = items.findIndex((i) => i.param === item.param && i.code === item.code);
  const prev = index > 0 ? items[index - 1] : null;
  const next = index >= 0 && index < items.length - 1 ? items[index + 1] : null;
  const decidable = (PARAMS as readonly string[]).includes(item.param);

  const save = useMutation({
    mutationFn: (_then: Stage2Item | null) =>
      put<Stage2Item>(`/api/revenue/stage2/runs/${runId}/reviews`, { param: item.param, code: item.code, decision, comment }),
    onSuccess: (_saved, then) => {
      client.invalidateQueries({ queryKey: ["stage2-items", runId] });
      client.invalidateQueries({ queryKey: ["stage2-item", runId, item.param, item.code] });
      client.invalidateQueries({ queryKey: ["stage2-run", runId] });
      client.invalidateQueries({ queryKey: ["stage2-runs"] });
      toast(`Review saved for ${PARAM_LABEL[item.param]} ${item.code || item.name}`);
      if (then) onNavigate(then);
    },
  });

  const canReview = decidable && runState !== "approved" && (can(user, "maker") || can(user, "checker"));
  const dirty = decision !== (item.review?.decision ?? null) || comment !== (item.review?.comment ?? "");
  const d = detail.data;

  return (
    <Drawer
      subtitle={PARAM_LABEL[item.param]}
      title={
        <>
          {codeLabel(item.code, item.name) || "—"} <Badge tone={STAGE2_TONE[item.status]}>{item.status}</Badge>
          {item.unmapped && <Badge tone="warn">not in masters</Badge>}
        </>
      }
      onClose={onClose}
      headerExtra={
        items.length > 1 && index >= 0 ? (
          <span className="mr-1 flex items-center gap-1 text-xs text-slate-500">
            <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!prev} onClick={() => prev && onNavigate(prev)} aria-label="Previous item" title="Previous item">
              <ChevronLeft size={16} />
            </button>
            <span className="num">{index + 1} / {items.length}</span>
            <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!next} onClick={() => next && onNavigate(next)} aria-label="Next item" title="Next item">
              <ChevronRight size={16} />
            </button>
          </span>
        ) : null
      }
      footer={
        canReview ? (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {dirty && <span className="mr-auto text-xs text-amber-700">Unsaved changes</span>}
            <Button variant="secondary" disabled={!dirty} loading={save.isPending && save.variables === null} onClick={() => save.mutate(null)}>Save</Button>
            {next && (
              <Button disabled={!dirty} loading={save.isPending && save.variables !== null} onClick={() => save.mutate(next)}>
                Save &amp; next <ChevronRight size={16} />
              </Button>
            )}
          </div>
        ) : undefined
      }
    >
      <p className="text-sm text-slate-600">{STAGE2_STATUS_HINT[item.status]}</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Figure label="EMSIS (Final EMSIS)" amount={item.emsis_paise} rows={item.emsis_rows} unit="rows" />
        <Figure label="SAP system postings" amount={item.sap_paise} rows={item.sap_rows} unit="lines" />
        <Figure label="Difference (EMSIS − SAP)" amount={item.gap_paise} rows={null} unit="" bad={Math.abs(item.gap_paise) > tolerance} />
      </div>

      {detail.isLoading ? (
        <PageLoader />
      ) : d ? (
        <>
          {item.param !== "order" && <OrdersTable orders={d.orders} />}
          <LinesTable title="EMSIS rows" total={d.emsis.total} lines={d.emsis.items} side="emsis" />
          <LinesTable title="SAP lines" total={d.sap.total} lines={d.sap.items} side="sap" />
          {d.manual.total > 0 && (
            <>
              <Alert level="info" title={`${number(d.manual.total)} manual SAP entries (Type SS) on this ${PARAM_LABEL[item.param].toLowerCase()}: ${rupees(d.manual.amount_paise)}`}>
                They are not part of any EMSIS bill, so they are left out of this check and listed under Manual entries. A reclass here can explain a
                difference Finance sees when manual entries are included.
              </Alert>
              <LinesTable title="Manual entries (not compared)" total={d.manual.total} lines={d.manual.items} side="sap" />
            </>
          )}
        </>
      ) : (
        <Alert level="error">Could not load the rows.</Alert>
      )}

      {decidable ? (
        <section className="space-y-3 rounded-lg border border-slate-200 p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold">Review decision</h3>
            {item.review && <p className="text-xs text-slate-500">Last saved by {item.review.by} on {dateTime(item.review.at)}</p>}
          </div>
          {!item.needs_decision && <p className="text-xs text-slate-500">No decision is needed for this item; you can still leave a note.</p>}
          <DecisionPicker value={decision} onChange={setDecision} disabled={!canReview} />
          <Textarea value={comment} onChange={(e) => setComment(e.target.value)} disabled={!canReview} aria-label="Comment" className="h-24"
            placeholder="What explains the difference (e.g. which RO, a hand adjustment), or what must be fixed in EMSIS / SAP" />
          {save.error && <Alert level="error">{save.error.message}</Alert>}
          {runState === "approved" && <p className="text-xs text-slate-500">This run is approved and locked.</p>}
        </section>
      ) : (
        <p className="text-xs text-slate-500">The order view explains differences; decisions are made on Frequency, Vertical and Parent IO.</p>
      )}
    </Drawer>
  );
}
