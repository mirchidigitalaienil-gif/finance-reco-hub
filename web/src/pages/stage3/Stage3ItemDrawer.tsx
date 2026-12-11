import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";

import { can, useUser } from "../../auth";
import { DecisionPicker } from "../../components/Decision";
import { Drawer } from "../../components/Drawer";
import { useToast } from "../../components/toast";
import { Alert, Badge, Button, PageLoader, Textarea, cn } from "../../components/ui";
import { api, put, query, type RunState } from "../../lib/api";
import { dateTime, rupees } from "../../lib/format";
import {
  PAIR_LEVEL,
  STAGE3_STATUS_HINT,
  STAGE3_TONE,
  itemKey,
  type Stage3Item,
  type Stage3ItemDetail,
  type Stage3Line,
} from "../../lib/stage3";

function Figure({ label, amount, lines, note, bad }: { label: string; amount: number | null; lines: number | null; note?: string; bad?: boolean }) {
  return (
    <div className={cn("rounded-lg border p-3", bad ? "border-red-200 bg-red-50" : "border-slate-200 bg-slate-50")}>
      <div className="text-xs text-slate-500">{label}</div>
      <div className={cn("num text-base font-semibold", bad && "text-red-700")}>{amount === null ? "—" : rupees(amount)}</div>
      <div className="text-xs text-slate-500">{lines === null ? note ?? "" : `${lines} line${lines === 1 ? "" : "s"}${note ? ` · ${note}` : ""}`}</div>
    </div>
  );
}

function Lines({ title, lines, side }: { title: string; lines: Stage3Line[]; side: "sap" | "tracker" }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-sm font-semibold">{title} <span className="font-normal text-slate-500">· {lines.length}</span></h3>
      {lines.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-500">None.</p>
      ) : (
        <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-slate-50 text-left text-slate-500">
              <tr>
                <th className="px-2.5 py-1.5 font-medium">{side === "sap" ? "Row" : "File / row"}</th>
                <th className="px-2.5 py-1.5 font-medium">Document · PC · GL</th>
                <th className="px-2.5 py-1.5 font-medium">{side === "sap" ? "Header text / text" : "Type · RO · client"}</th>
                <th className="px-2.5 py-1.5 font-medium">Paired</th>
                <th className="px-2.5 py-1.5 text-right font-medium">Amount</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.line_id} className="border-t border-slate-100 align-top">
                  <td className="px-2.5 py-1.5">{side === "sap" ? `${l.doc_type ?? ""} ${l.excel_row}` : <span title={l.file_name}>{(l.file_name ?? "").slice(0, 22)} · {l.excel_row}</span>}</td>
                  <td className="px-2.5 py-1.5"><div className="font-medium">{l.document_no || "—"}</div><div className="text-slate-500">{l.profit_center} · {side === "sap" ? l.account : l.gl_code}</div></td>
                  <td className="max-w-[240px] px-2.5 py-1.5">
                    <div className="truncate" title={side === "sap" ? [l.header_text, l.text].filter(Boolean).join(" · ") : [l.entry_type, l.release_order, l.client].filter(Boolean).join(" · ")}>
                      {side === "sap" ? [l.header_text, l.text].filter(Boolean).join(" · ") : [l.entry_type, l.release_order && `RO ${l.release_order}`, l.client].filter(Boolean).join(" · ")}
                    </div>
                    {l.duplicate && <Badge tone="warn">also in another file</Badge>}
                  </td>
                  <td className="px-2.5 py-1.5">
                    {l.paired_with ? (
                      <span title={l.pair_level ? PAIR_LEVEL[l.pair_level] : undefined}>
                        {l.paired_with}{l.sign_reversed && <span className="ml-1 text-amber-700">· sign reversed</span>}
                        {side === "sap" && l.pair_level && l.pair_level > 2 && <div className="text-amber-700">{PAIR_LEVEL[l.pair_level]}</div>}
                      </span>
                    ) : <span className="text-red-600">not paired</span>}
                  </td>
                  <td className="num px-2.5 py-1.5 text-right whitespace-nowrap">{rupees(l.amount_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function Stage3ItemDrawer({ runId, runState, tolerance, item, items, onNavigate, onClose }: {
  runId: number;
  runState: RunState;
  tolerance: number;
  item: Stage3Item;
  items: Stage3Item[];
  onNavigate: (item: Stage3Item) => void;
  onClose: () => void;
}) {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const detail = useQuery({
    queryKey: ["stage3-item", runId, itemKey(item)],
    queryFn: () => api<Stage3ItemDetail>(`/api/revenue/stage3/runs/${runId}/item${query({ document_no: item.document_no, profit_center: item.profit_center })}`),
  });
  const [decision, setDecision] = useState<string | null>(item.review?.decision ?? null);
  const [comment, setComment] = useState(item.review?.comment ?? "");
  useEffect(() => {
    setDecision(item.review?.decision ?? null);
    setComment(item.review?.comment ?? "");
  }, [item.document_no, item.profit_center, item.review]);

  const index = items.findIndex((i) => itemKey(i) === itemKey(item));
  const prev = index > 0 ? items[index - 1] : null;
  const next = index >= 0 && index < items.length - 1 ? items[index + 1] : null;
  const save = useMutation({
    mutationFn: (_then: Stage3Item | null) =>
      put<Stage3Item>(`/api/revenue/stage3/runs/${runId}/reviews`, { document_no: item.document_no, profit_center: item.profit_center, decision, comment }),
    onSuccess: (_saved, then) => {
      client.invalidateQueries({ queryKey: ["stage3-items", runId] });
      client.invalidateQueries({ queryKey: ["stage3-run", runId] });
      client.invalidateQueries({ queryKey: ["stage3-runs"] });
      toast(`Review saved for ${item.document_no || "(no document)"} · ${item.profit_center}`);
      if (then) onNavigate(then);
    },
  });
  const canReview = runState !== "approved" && (can(user, "maker") || can(user, "checker"));
  const dirty = decision !== (item.review?.decision ?? null) || comment !== (item.review?.comment ?? "");
  const d = detail.data;

  return (
    <Drawer
      subtitle="Manual entry"
      title={<>{item.document_no || "(no document)"} · {item.profit_center} <Badge tone={STAGE3_TONE[item.status]}>{item.status}</Badge></>}
      onClose={onClose}
      headerExtra={items.length > 1 && index >= 0 ? (
        <span className="mr-1 flex items-center gap-1 text-xs text-slate-500">
          <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!prev} onClick={() => prev && onNavigate(prev)} aria-label="Previous item"><ChevronLeft size={16} /></button>
          <span className="num">{index + 1} / {items.length}</span>
          <button className="rounded-md p-1.5 hover:bg-slate-100 disabled:opacity-30" disabled={!next} onClick={() => next && onNavigate(next)} aria-label="Next item"><ChevronRight size={16} /></button>
        </span>
      ) : null}
      footer={canReview ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          {dirty && <span className="mr-auto text-xs text-amber-700">Unsaved changes</span>}
          <Button variant="secondary" disabled={!dirty} loading={save.isPending && save.variables === null} onClick={() => save.mutate(null)}>Save</Button>
          {next && <Button disabled={!dirty} loading={save.isPending && save.variables !== null} onClick={() => save.mutate(next)}>Save &amp; next <ChevronRight size={16} /></Button>}
        </div>
      ) : undefined}
    >
      <p className="text-sm text-slate-600">{STAGE3_STATUS_HINT[item.status]}</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Figure label="SAP (as posted)" amount={item.sap_paise} lines={item.sap_lines} note={item.doc_type ?? undefined} />
        <Figure label="Trackers (as typed)" amount={item.tracker_paise} lines={item.tracker_lines} note={item.files.length ? `${item.files.length} file${item.files.length === 1 ? "" : "s"}` : undefined} />
        <Figure label="Difference (SAP − tracker, SAP sign)" amount={item.gap_paise} lines={null} bad={Math.abs(item.gap_paise) > tolerance} />
      </div>
      {item.tracker_pcs.length > 0 && item.tracker_pcs.some((pc) => pc !== item.profit_center) && (
        <Alert level="warning">The tracker has {item.tracker_pcs.join(", ")} for this entry; SAP has {item.profit_center}, which the final file uses.</Alert>
      )}
      {item.tracker_docs.length > 0 && item.tracker_docs.some((doc) => doc !== item.document_no) && (
        <Alert level="warning">The tracker files these lines under document {item.tracker_docs.join(", ")}; SAP posted them as {item.document_no}.</Alert>
      )}
      {(item.header_text || item.text) && <p className="text-xs text-slate-500">SAP: {[item.header_text, item.text].filter(Boolean).join(" · ")}</p>}
      {detail.isLoading ? <PageLoader /> : d ? (
        <>
          <Lines title="SAP manual lines" lines={d.sap} side="sap" />
          <Lines title="Tracker lines (GL 5)" lines={d.tracker} side="tracker" />
        </>
      ) : <Alert level="error">Could not load the lines.</Alert>}
      {item.needs_decision || item.review ? (
        <section className="space-y-3 rounded-lg border border-slate-200 p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold">Review decision</h3>
            {item.review && <p className="text-xs text-slate-500">Last saved by {item.review.by} on {dateTime(item.review.at)}</p>}
          </div>
          <DecisionPicker value={decision} onChange={setDecision} disabled={!canReview} />
          <Textarea value={comment} onChange={(e) => setComment(e.target.value)} disabled={!canReview} rows={3}
            placeholder="What explains it, or what must be corrected (e.g. the tracker's PC)" aria-label="Comment" />
        </section>
      ) : <p className="text-xs text-slate-500">No decision needed for this item.</p>}
    </Drawer>
  );
}
