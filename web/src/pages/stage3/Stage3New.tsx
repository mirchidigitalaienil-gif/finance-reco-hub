import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Play, Trash2, Upload as UploadIcon } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { Problems } from "../../components/DropZone";
import { useToast } from "../../components/toast";
import { Alert, Button, Card, CardHeader, Checklist, Field, Input, PageHeader, Select, Spinner, StateBadge, cn } from "../../components/ui";
import { ApiError, api, post, type Upload } from "../../lib/api";
import { monthLabel, number, rupees } from "../../lib/format";
import type { Stage2RunListItem } from "../../lib/stage2";
import type { Stage3Run } from "../../lib/stage3";

const crumbs = [{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 3", to: "/revenue/stage3" }, { label: "New" }];

type TrackerUpload = Upload & { sheet?: string; revenue_lines?: number; revenue_paise?: number };
type Slot = { key: string; name: string; upload: TrackerUpload | null; error: string | null };

/** Several tracker files at once: each is uploaded and read on its own, then listed with what was found. */
function TrackerFiles({ slots, setSlots }: { slots: Slot[]; setSlots: (fn: (s: Slot[]) => Slot[]) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const send = async (file: File) => {
    const key = `${file.name}-${file.size}-${Date.now()}-${Math.random()}`;
    setSlots((s) => [...s, { key, name: file.name, upload: null, error: null }]);
    const form = new FormData();
    form.append("source", "manual_tracker");
    form.append("file", file);
    try {
      const upload = await api<TrackerUpload>("/api/uploads", { method: "POST", body: form });
      setSlots((s) => s.map((x) => (x.key === key ? { ...x, upload } : x)));
    } catch (e) {
      setSlots((s) => s.map((x) => (x.key === key ? { ...x, error: e instanceof Error ? e.message : "Upload failed" } : x)));
    }
  };
  const pick = (files: FileList | null) => {
    Array.from(files ?? []).forEach((f) => void send(f));
    if (input.current) input.current.value = "";
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    pick(e.dataTransfer.files);
  };
  return (
    <Card>
      <CardHeader title="2. Manual entry trackers" description="Every team's tracker for the month, in Finance's template; drop them all at once" />
      <div className="space-y-3 p-4">
        <input ref={input} type="file" multiple accept=".xlsb,.xlsx,.xls,.csv" className="hidden" onChange={(e) => pick(e.target.files)} />
        <div role="button" tabIndex={0} aria-label="Manual entry trackers: choose files"
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
          onClick={() => input.current?.click()}
          className={cn("flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-7 text-center text-sm transition-colors",
            drag ? "border-brand-600 bg-brand-50" : "border-slate-300 hover:border-slate-400 hover:bg-slate-50")}>
          <span className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-500"><UploadIcon size={18} /></span>
          <span className="font-medium">{drag ? "Drop to upload" : "Drop the tracker files here, or click to choose (several at once)"}</span>
          <span className="text-xs text-slate-500">The sheet with the template is found in each file, whatever it is called. Only revenue lines (GL code starting with 5) are compared.</span>
        </div>
        {slots.length > 0 && (
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {slots.map((s) => {
              const u = s.upload;
              return (
                <li key={s.key} className="space-y-2 p-3">
                  <div className="flex items-start gap-3">
                    {u || s.error ? <FileSpreadsheet size={18} className={cn("mt-0.5 shrink-0", s.error || (u && !u.ok) ? "text-red-600" : "text-emerald-700")} /> : <Spinner />}
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium" title={s.name}>{s.name}</div>
                      {u && (
                        <div className="num text-xs text-slate-500">
                          {number(u.rows)} lines · sheet found by its headers · total of revenue lines {rupees(u.net_paise)} (as typed)
                        </div>
                      )}
                      {!u && !s.error && <div className="text-xs text-slate-500">Reading…</div>}
                    </div>
                    <Button variant="ghost" size="sm" onClick={() => setSlots((x) => x.filter((y) => y.key !== s.key))} aria-label={`Remove ${s.name}`}>
                      <Trash2 size={14} />
                    </Button>
                  </div>
                  {s.error && <Alert level="error">{s.error}</Alert>}
                  {u && <Problems problems={u.problems} />}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Card>
  );
}

export function Stage3New() {
  const user = useUser();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [params] = useSearchParams();
  const [stage2Id, setStage2Id] = useState<number | null>(params.get("stage2") ? Number(params.get("stage2")) : null);
  const [slots, setSlots] = useState<Slot[]>([]);
  const [serial, setSerial] = useState("");
  const [serialTouched, setSerialTouched] = useState(false);
  const [tolerance, setTolerance] = useState("10");

  const stage2Runs = useQuery({ queryKey: ["stage2-runs"], queryFn: () => api<Stage2RunListItem[]>("/api/revenue/stage2/runs") });
  useEffect(() => {
    if (stage2Id === null && stage2Runs.data?.length) setStage2Id(stage2Runs.data[0].id);
  }, [stage2Id, stage2Runs.data]);
  const stage2 = stage2Runs.data?.find((r) => r.id === stage2Id) ?? null;
  const next = useQuery({
    queryKey: ["stage3-next-serial", stage2?.month],
    queryFn: () => api<{ next_serial: number | null }>(`/api/revenue/stage3/next-serial?month=${stage2!.month}`),
    enabled: !!stage2,
  });
  useEffect(() => {
    if (!serialTouched && next.data?.next_serial) setSerial(String(next.data.next_serial));
  }, [next.data, serialTouched]);

  const uploads = slots.map((s) => s.upload).filter((u): u is TrackerUpload => !!u);
  const busy = slots.some((s) => !s.upload && !s.error);
  const run = useMutation({
    mutationFn: () =>
      post<Stage3Run>("/api/revenue/stage3/runs", {
        stage2_run_id: stage2Id, tracker_upload_ids: uploads.map((u) => u.id), start_serial: Number(serial),
        tolerance_rupees: Number(tolerance),
      }),
    onSuccess: (r) => {
      client.invalidateQueries({ queryKey: ["stage3-runs"] });
      toast(`Stage 3 for ${monthLabel(r.month)} is ready`);
      navigate(`/revenue/stage3/runs/${r.id}`);
    },
  });

  if (!can(user, "maker"))
    return (
      <div className="space-y-5">
        <PageHeader title="New stage 3 reconciliation" crumbs={crumbs} />
        <Alert level="info">Only makers start reconciliations.</Alert>
      </div>
    );

  const serialOk = /^\d+$/.test(serial.trim()) && Number(serial) >= 1;
  const toleranceOk = tolerance.trim() !== "" && Number(tolerance) >= 0;
  const filesOk = uploads.length > 0 && uploads.every((u) => u.ok) && !busy && slots.every((s) => !s.error);
  const ready = !!stage2 && filesOk && serialOk && toleranceOk;
  const problems = run.error instanceof ApiError ? run.error.problems : [];

  return (
    <div className="space-y-5">
      <PageHeader title="New stage 3 reconciliation" crumbs={crumbs}
        description="Manual entries: pick the month's stage 2 reconciliation (it brings the Final EMSIS, the SAP dump and the PTOC), then upload every team's manual entry tracker. The Hub merges them, compares them with SAP's manual entries and builds the final revenue file." />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Card>
          <CardHeader title="1. The month's stage 2 run" description="Final EMSIS vs SAP for the same month" />
          <div className="space-y-3 p-4">
            {stage2Runs.data && !stage2Runs.data.length ? (
              <Alert level="info">No stage 2 reconciliation yet. <Link to="/revenue/stage2/new" className="font-medium underline">Start one</Link> first.</Alert>
            ) : (
              <Field label="Stage 2 reconciliation">
                <Select value={stage2Id ?? ""} onChange={(e) => { setStage2Id(Number(e.target.value)); setSerialTouched(false); }}>
                  {(stage2Runs.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {monthLabel(r.month)} · run #{r.id} · {r.state === "approved" ? "approved" : r.state === "submitted" ? "awaiting approval" : "draft"}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            {stage2 && (
              <dl className="num grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-lg bg-slate-50 p-3 text-sm">
                <dt className="text-slate-500">Month</dt>
                <dd className="font-medium">{monthLabel(stage2.month)} <span className="text-slate-500">(SAP {stage2.period})</span></dd>
                <dt className="text-slate-500">Final EMSIS</dt>
                <dd className="font-medium">{rupees(stage2.totals.emsis.net_paise)}</dd>
                <dt className="text-slate-500">SAP manual entries</dt>
                <dd className="font-medium">{number(stage2.totals.sap_manual.lines)} lines</dd>
                <dt className="text-slate-500">State</dt>
                <dd><StateBadge state={stage2.state} /></dd>
              </dl>
            )}
            {stage2 && stage2.state !== "approved" && (
              <Alert level="warning">Stage 2 is not approved yet. You can run stage 3 now, but its figures may still change.</Alert>
            )}
          </div>
        </Card>
        <TrackerFiles slots={slots} setSlots={setSlots} />
      </div>

      <Card className="grid grid-cols-1 gap-6 p-4 sm:p-5 lg:grid-cols-[1fr_1fr_auto] lg:items-start">
        <div className="space-y-4">
          <Field label="Starting Sl.No. of the final file" hint={next.data?.next_serial ? `Continues the year to date: one after the latest earlier month (${number(next.data.next_serial - 1)}).` : "The final file numbers its rows from the start of the year: the first row of this month (e.g. 49151 for July 2026)."}>
            <Input type="number" min={1} value={serial} onChange={(e) => { setSerial(e.target.value); setSerialTouched(true); }} className="w-40" />
          </Field>
          <Field label="Rounding limit (₹)" hint="Per item and per station.">
            <Input type="number" min={0} step="0.01" value={tolerance} onChange={(e) => setTolerance(e.target.value)} className="w-36" />
          </Field>
        </div>
        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Before you run</div>
          <Checklist
            items={[
              { label: "Stage 2 reconciliation chosen", ok: !!stage2, pending: stage2Runs.isLoading },
              { label: `Trackers uploaded and readable (${number(uploads.length)})`, ok: filesOk, pending: !slots.length || busy },
              { label: "Starting Sl.No. given", ok: serialOk, pending: !serial },
            ]}
          />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!ready} loading={run.isPending} onClick={() => run.mutate()}>
          {!run.isPending && <Play size={16} />} Run stage 3
        </Button>
      </Card>
      {run.error && <Alert level="error">{run.error.message}</Alert>}
      <Problems problems={problems} />
    </div>
  );
}
