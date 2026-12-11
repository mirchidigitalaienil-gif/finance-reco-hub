import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, CircleDashed, Download, FileSpreadsheet, History, Lock, Plus, RefreshCw, Settings2, TriangleAlert, Upload as UploadIcon, X } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { useParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { Problems } from "../../components/DropZone";
import { SignOff } from "../../components/SignOff";
import { useToast } from "../../components/toast";
import { Alert, AnchorButton, Button, Card, Field, Fold, Input, LinkButton, PageHeader, PageLoader, Spinner, StateBadge, cn } from "../../components/ui";
import { ApiError, api, post, put, type Problem, type Upload } from "../../lib/api";
import { STAGE_INFO, type Close, type CloseStage, type Fact, type Slot } from "../../lib/close";
import { dateTime, monthLabel, number, rupees, rupeesShort } from "../../lib/format";

type Tone = "done" | "todo" | "wait" | "busy" | "bad";

const toneDot: Record<Tone, string> = {
  done: "bg-emerald-500 text-white",
  todo: "bg-amber-400 text-white",
  wait: "bg-slate-200 text-slate-500",
  busy: "bg-sky-100 text-sky-700",
  bad: "bg-red-500 text-white",
};

/** Where a stage stands, in two words, and how loud to say it. */
function stageState(s: CloseStage, busy: boolean): { tone: Tone; text: string } {
  if (busy) return { tone: "busy", text: "Running…" };
  if (s.status === "failed") return { tone: "bad", text: "Could not run" };
  if (s.status === "stale") return { tone: "todo", text: "Run again" };
  if (s.status === "waiting") return { tone: "wait", text: s.waiting_for.filter((w) => !w.startsWith("stage ")).join(", ") || `After stage ${s.stage - 1}` };
  if (!s.run?.controls_ok) return { tone: "bad", text: "Controls off" };
  if (s.run.pending) return { tone: "todo", text: `${number(s.run.pending)} to decide` };
  return { tone: "done", text: "Done" };
}

function Dot({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold", toneDot[tone])}>
      {tone === "busy" ? <Spinner small /> : tone === "done" ? <Check size={15} strokeWidth={3} /> : tone === "bad" ? <TriangleAlert size={14} /> : children}
    </span>
  );
}

/** The month at a glance: three stages and the sign-off, each one line. */
function Progress({ close, busyFrom }: { close: Close; busyFrom: number | null }) {
  const signTone: Tone = close.state === "approved" ? "done" : close.state === "submitted" ? "todo" : "wait";
  const signText = close.state === "approved" ? `Approved · ${close.approved_by}` : close.state === "submitted" ? "Awaiting checker" : close.checks.every((c) => c.ok) ? "Ready to submit" : "After the stages";
  const steps = [
    ...close.stages.map((s) => ({ key: `s${s.stage}`, n: s.stage, title: STAGE_INFO[s.stage].short, ...stageState(s, busyFrom !== null && s.stage >= busyFrom) })),
    { key: "sign", n: 4, title: "Sign-off", tone: signTone, text: signText },
  ];
  return (
    <Card className="grid grid-cols-2 divide-slate-100 lg:grid-cols-4 lg:divide-x">
      {steps.map((st) => (
        <a key={st.key} href={`#${st.key}`} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50">
          <Dot tone={st.tone}>{st.n}</Dot>
          <div className="min-w-0">
            <div className="text-xs font-medium text-slate-500">{st.n < 4 ? `Stage ${st.n} · ` : ""}{st.title}</div>
            <div className={cn("truncate text-sm font-semibold", st.tone === "todo" ? "text-amber-700" : st.tone === "bad" ? "text-red-700" : st.tone === "done" ? "text-emerald-700" : "text-slate-700")}>{st.text}</div>
          </div>
        </a>
      ))}
    </Card>
  );
}

function FactTile({ f }: { f: Fact }) {
  const money = f.kind === "money";
  return (
    <div className="min-w-0 rounded-lg bg-slate-50 px-3 py-2">
      <div className="truncate text-xs text-slate-500">{f.label}</div>
      <div className="num truncate text-base font-semibold text-slate-900" title={money ? rupees(f.value) : undefined}>
        {money ? rupeesShort(f.value) : number(f.value)}
      </div>
    </div>
  );
}

async function uploadFile(source: string, file: File): Promise<Upload> {
  const form = new FormData();
  form.append("source", source);
  form.append("file", file);
  return api<Upload>("/api/uploads", { method: "POST", body: form });
}

/** One file of the month as a single line: name, rows and amount; a small drop target while empty. */
function FileSlot({ label, source, upload, editable, onUploaded }: {
  label: string;
  source: string;
  upload: Upload | null;
  editable: boolean;
  onUploaded: (u: Upload) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [problems, setProblems] = useState<Problem[]>([]);
  const send = useMutation({
    mutationFn: (file: File) => uploadFile(source, file),
    onMutate: () => setProblems([]),
    onSuccess: (u) => (u.ok ? onUploaded(u) : setProblems(u.problems.filter((p) => p.level === "error"))),
  });
  const pick = (files: FileList | null) => {
    if (files?.[0]) send.mutate(files[0]);
    if (input.current) input.current.value = "";
  };
  const drop = editable ? {
    onDragOver: (e: DragEvent) => { e.preventDefault(); setDrag(true); },
    onDragLeave: () => setDrag(false),
    onDrop: (e: DragEvent) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files); },
  } : {};
  const amount = source === "ptoc" ? null : upload?.net_paise;
  return (
    <div className="space-y-1.5">
      <input ref={input} type="file" accept=".xlsb,.xlsx,.xls,.csv" className="hidden" onChange={(e) => pick(e.target.files)} />
      {upload && !send.isPending ? (
        <div {...drop} className={cn("flex items-center gap-2.5 rounded-lg border px-3 py-2", drag ? "border-brand-600 bg-brand-50" : "border-slate-200")}>
          <FileSpreadsheet size={18} className="shrink-0 text-emerald-600" />
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-medium tracking-wide text-slate-400 uppercase">{label}</div>
            <div className="truncate text-sm font-medium text-slate-800" title={upload.file_name}>{upload.file_name}</div>
          </div>
          <div className="num hidden shrink-0 text-right text-xs text-slate-500 sm:block">
            <div>{number(upload.rows)} rows</div>
            {amount !== null && amount !== undefined && <div title={rupees(amount)}>{rupeesShort(amount)}</div>}
          </div>
          {editable && (
            <Button variant="ghost" size="sm" onClick={() => input.current?.click()} aria-label={`Replace ${label}`} title="Replace">
              <RefreshCw size={14} />
            </Button>
          )}
        </div>
      ) : editable ? (
        <button type="button" {...drop} onClick={() => input.current?.click()}
          className={cn("flex w-full items-center gap-2.5 rounded-lg border-2 border-dashed px-3 py-2.5 text-left text-sm transition-colors",
            drag ? "border-brand-600 bg-brand-50" : "border-slate-300 text-slate-500 hover:border-slate-400 hover:bg-slate-50")}>
          {send.isPending ? <Spinner small /> : <UploadIcon size={16} className="shrink-0" />}
          <span className="font-medium text-slate-700">{send.isPending ? "Reading…" : label}</span>
          <span className="ml-auto text-xs">{drag ? "Drop" : "Drop or click"}</span>
        </button>
      ) : (
        <div className="flex items-center gap-2.5 rounded-lg border border-dashed border-slate-200 px-3 py-2.5 text-sm text-slate-400">
          <CircleDashed size={16} /> {label}
        </div>
      )}
      {send.error && <Alert level="error">{send.error.message}</Alert>}
      <Problems problems={problems} />
    </div>
  );
}

/** The trackers as compact chips, plus one target that takes several files at once. */
function Trackers({ close, editable, busy, onAttach, onRemove }: {
  close: Close;
  editable: boolean;
  busy: boolean;
  onAttach: (ids: number[]) => void;
  onRemove: (id: number) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [reading, setReading] = useState(0);
  const [failed, setFailed] = useState<{ name: string; message: string; problems: Problem[] }[]>([]);
  const send = async (files: File[]) => {
    if (!files.length) return;
    setFailed([]);
    setReading(files.length);
    const results = await Promise.all(files.map(async (file) => {
      try {
        const u = await uploadFile("manual_tracker", file);
        return u.ok ? { ok: u } : { bad: { name: file.name, message: "Has errors", problems: u.problems.filter((p) => p.level === "error") } };
      } catch (e) {
        return { bad: { name: file.name, message: e instanceof Error ? e.message : "Upload failed", problems: [] } };
      }
    }));
    setReading(0);
    setFailed(results.flatMap((r) => (r.bad ? [r.bad] : [])));
    const ids = results.flatMap((r) => (r.ok ? [r.ok.id] : []));
    if (ids.length) onAttach(ids);
  };
  const pick = (list: FileList | null) => {
    void send(Array.from(list ?? []));
    if (input.current) input.current.value = "";
  };
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {close.files.trackers.map((u) => (
          <div key={u.id} className="flex items-center gap-2.5 rounded-lg border border-slate-200 px-3 py-2">
            <FileSpreadsheet size={18} className="shrink-0 text-emerald-600" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium text-slate-800" title={u.file_name}>{u.file_name}</div>
              <div className="num text-xs text-slate-500">{number(u.rows)} lines · <span title={rupees(u.net_paise)}>{rupeesShort(u.net_paise)}</span></div>
            </div>
            {editable && (
              <Button variant="ghost" size="sm" onClick={() => onRemove(u.id)} disabled={busy} aria-label={`Remove ${u.file_name}`} title="Remove">
                <X size={14} />
              </Button>
            )}
          </div>
        ))}
        {editable && (
          <>
            <input ref={input} type="file" multiple accept=".xlsb,.xlsx,.xls,.csv" className="hidden" onChange={(e) => pick(e.target.files)} />
            <button type="button" onClick={() => input.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files); }}
              className={cn("flex min-h-12 items-center justify-center gap-2 rounded-lg border-2 border-dashed px-3 py-2 text-sm font-medium transition-colors",
                drag ? "border-brand-600 bg-brand-50 text-brand-700" : "border-slate-300 text-slate-600 hover:border-slate-400 hover:bg-slate-50")}>
              {reading ? <><Spinner small /> Reading {reading}…</> : <><Plus size={16} /> {close.files.trackers.length ? "Add trackers" : "Manual entry trackers"}</>}
            </button>
          </>
        )}
      </div>
      {failed.map((f) => (
        <div key={f.name} className="space-y-1.5">
          <Alert level="error" title={f.name}>{f.message}</Alert>
          <Problems problems={f.problems} />
        </div>
      ))}
    </div>
  );
}

/** One stage: header with its state and action, its numbers, then its files. */
function StageCard({ s, busy, editable, again, onRunAgain, children }: {
  s: CloseStage;
  busy: boolean;
  editable: boolean;
  again: boolean;
  onRunAgain: () => void;
  children: ReactNode;
}) {
  const info = STAGE_INFO[s.stage];
  const run = s.run;
  const state = stageState(s, busy);
  return (
    <Card className="scroll-mt-6" >
      <div id={`s${s.stage}`} className="flex flex-wrap items-center gap-3 px-4 pt-4">
        <Dot tone={state.tone}>{s.stage}</Dot>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold text-slate-900">{info.short}</h2>
          <div className="text-xs text-slate-500">
            {run ? <>Run #{run.id} · {dateTime(run.created_at)}</> : "Not run yet"}
          </div>
        </div>
        {run && <StateBadge state={run.state} />}
        {editable && run && s.status !== "waiting" && (
          <Button variant="ghost" size="sm" onClick={onRunAgain} loading={again} title="Run this stage again">
            {!again && <RefreshCw size={14} />}
          </Button>
        )}
        {run && (
          <LinkButton to={info.href(run.id)} size="sm" variant={run.pending ? "primary" : "secondary"}>
            {run.pending ? `Decide ${number(run.pending)}` : "Open"} <ArrowRight size={14} />
          </LinkButton>
        )}
      </div>
      <div className="space-y-3 p-4">
        {s.error && (
          <div className="space-y-1.5">
            <Alert level="error">{s.error.message}</Alert>
            <Problems problems={s.error.problems} />
          </div>
        )}
        {s.status === "stale" && !busy && <Alert level="warning">A file or setting changed: run this stage again.</Alert>}
        {run && (
          <div className={cn("grid grid-cols-2 gap-2", run.facts.length >= 4 ? "sm:grid-cols-4" : "sm:grid-cols-3")}>
            {run.facts.map((f) => <FactTile key={f.label} f={f} />)}
          </div>
        )}
        {run && run.pending > 0 && (
          <div className="text-sm text-amber-800"><span className="font-medium">To decide:</span> {run.pending_detail}</div>
        )}
        {children}
      </div>
    </Card>
  );
}

function Settings({ close, editable, onSave, saving }: {
  close: Close;
  editable: boolean;
  onSave: (body: { tolerance_rupees: number; start_serial: number | null }) => void;
  saving: boolean;
}) {
  const s = close.settings;
  const [tolerance, setTolerance] = useState(String(s.tolerance_paise / 100));
  const [serial, setSerial] = useState(s.start_serial === null ? "" : String(s.start_serial));
  useEffect(() => {
    setTolerance(String(s.tolerance_paise / 100));
    setSerial(s.start_serial === null ? "" : String(s.start_serial));
  }, [s.tolerance_paise, s.start_serial]);
  const toleranceOk = tolerance.trim() !== "" && Number(tolerance) >= 0;
  const serialOk = serial.trim() === "" || (/^\d+$/.test(serial.trim()) && Number(serial) >= 1);
  const changed = Math.round(Number(tolerance) * 100) !== s.tolerance_paise || (serial.trim() === "" ? null : Number(serial)) !== s.start_serial;
  const needsSerial = s.effective_start_serial === null;
  return (
    <Fold icon={<Settings2 size={16} />} title="Settings" defaultOpen={needsSerial}
      description={`Rounding ₹${number(s.tolerance_paise / 100)} · Sl.No. from ${s.effective_start_serial ? number(s.effective_start_serial) : "—"}`}>
      <div className="space-y-3 p-4">
        <Field label="Rounding limit (₹)">
          <Input type="number" min={0} step="0.01" value={tolerance} disabled={!editable} onChange={(e) => setTolerance(e.target.value)} className="w-32" />
        </Field>
        <Field label="First Sl.No." hint={s.start_serial === null && s.effective_start_serial ? "Blank: continues the year" : needsSerial ? "Needed for stage 3" : undefined}>
          <Input type="number" min={1} value={serial} disabled={!editable} placeholder={s.effective_start_serial ? String(s.effective_start_serial) : "e.g. 49151"}
            onChange={(e) => setSerial(e.target.value)} className="w-32" />
        </Field>
        {editable && (
          <Button variant="secondary" size="sm" disabled={!changed || !toleranceOk || !serialOk} loading={saving}
            onClick={() => onSave({ tolerance_rupees: Number(tolerance), start_serial: serial.trim() === "" ? null : Number(serial) })}>
            Save and re-run
          </Button>
        )}
      </div>
    </Fold>
  );
}

export function ClosePage() {
  const { month = "" } = useParams();
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const key = ["close", month];
  const close = useQuery({ queryKey: key, queryFn: () => api<Close>(`/api/revenue/close/${month}`) });
  const [busyFrom, setBusyFrom] = useState<number | null>(null);

  const done = (c: Close) => {
    client.setQueryData(key, c);
    client.invalidateQueries({ queryKey: ["closes"] });
    for (const k of ["runs", "stage2-runs", "stage3-runs"]) client.invalidateQueries({ queryKey: [k] });
    const failed = c.stages.find((s) => s.error);
    if (failed) toast(`Stage ${failed.stage} could not run`);
  };
  const settled = () => setBusyFrom(null);
  const attach = useMutation({
    mutationFn: (v: { slot: Slot | "trackers"; ids: number[] }) => put<Close>(`/api/revenue/close/${month}/files`, { slot: v.slot, upload_ids: v.ids }),
    onMutate: (v) => setBusyFrom(v.slot === "trackers" ? 3 : v.slot === "sap" || v.slot === "ptoc" ? 2 : 1),
    onSuccess: done,
    onSettled: settled,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api<Close>(`/api/revenue/close/${month}/trackers/${id}`, { method: "DELETE" }),
    onMutate: () => setBusyFrom(3),
    onSuccess: done,
    onSettled: settled,
  });
  const settings = useMutation({
    mutationFn: (body: { tolerance_rupees: number; start_serial: number | null }) => put<Close>(`/api/revenue/close/${month}/settings`, body),
    onMutate: () => setBusyFrom(1),
    onSuccess: (c) => { done(c); toast("Settings saved"); },
    onSettled: settled,
  });
  const again = useMutation({
    mutationFn: (stage: number) => post<Close>(`/api/revenue/close/${month}/stages/${stage}/run`),
    onMutate: (stage) => setBusyFrom(stage),
    onSuccess: done,
    onSettled: settled,
  });

  if (close.isLoading) return <PageLoader />;
  const crumbs = [{ label: "Revenue close", to: "/revenue/close" }, { label: monthLabel(month) }];
  if (close.error || !close.data)
    return (
      <div className="space-y-5">
        <PageHeader title={monthLabel(month)} crumbs={crumbs} />
        <Alert level="error">{close.error?.message ?? "Not found"}</Alert>
      </div>
    );

  const c = close.data;
  const editable = can(user, "maker") && c.state === "draft";
  const busy = attach.isPending || remove.isPending || settings.isPending || again.isPending;
  const error = attach.error ?? remove.error ?? settings.error ?? again.error;
  const slot = (s: Slot, label: string) => (
    <FileSlot label={label} source={s === "sap" ? "sap_revenue" : s} upload={c.files[s]} editable={editable && !busy}
      onUploaded={(u) => attach.mutate({ slot: s, ids: [u.id] })} />
  );
  const built = c.stages.every((s) => s.status === "built");
  const controls = c.stages.every((s) => s.run?.controls_ok);
  const decisions = c.stages.map((s) => s.run?.pending ?? 0);

  return (
    <div className="space-y-4">
      <PageHeader
        title={`Revenue close · ${monthLabel(month)}`}
        tabTitle={`Revenue close ${month}`}
        crumbs={crumbs}
        badge={<StateBadge state={c.state} />}
        actions={c.stages.some((s) => s.run) && (
          <AnchorButton href={`/api/revenue/close/${month}/pack`}><Download size={16} /> Month pack</AnchorButton>
        )}
      />

      <Progress close={c} busyFrom={busyFrom} />
      {error && (
        <div className="space-y-1.5">
          <Alert level="error">{error.message}</Alert>
          <Problems problems={error instanceof ApiError ? error.problems : []} />
        </div>
      )}

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-4">
          {c.stages.map((s) => (
            <StageCard key={s.stage} s={s} editable={editable} busy={busyFrom !== null && s.stage >= busyFrom}
              again={again.isPending && again.variables === s.stage} onRunAgain={() => again.mutate(s.stage)}>
              {s.stage === 1 ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">{slot("obr", "OBR")}{slot("emsis", "EMSIS (ZEMSIS119)")}</div>
              ) : s.stage === 2 ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">{slot("sap", "SAP revenue dump")}{slot("ptoc", "PTOC report")}</div>
              ) : (
                <Trackers close={c} editable={editable} busy={busy} onAttach={(ids) => attach.mutate({ slot: "trackers", ids })} onRemove={(id) => remove.mutate(id)} />
              )}
            </StageCard>
          ))}
          {c.history.length > 0 && (
            <Fold icon={<History size={16} />} title="Run history" description={`${c.history.length} run${c.history.length === 1 ? "" : "s"} this month`}>
              <ul className="divide-y divide-slate-100 text-sm">
                {c.history.map((h, i) => (
                  <li key={i} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 px-4 py-2">
                    <span><span className="font-medium">Stage {h.stage} · #{h.new_run}</span> <span className="text-slate-500">{h.reason}</span></span>
                    <span className="text-xs text-slate-400">{h.carried ? `${number(h.carried)} decisions kept · ` : ""}{dateTime(h.at)}</span>
                  </li>
                ))}
              </ul>
            </Fold>
          )}
        </div>

        <div id="sign" className="space-y-4 lg:sticky lg:top-6">
          <SignOff run={c} apiBase={`/api/revenue/close/${month}`} onChanged={done}
            checks={[
              { label: built ? "All stages built" : "Stages still to build", ok: built },
              { label: "Control totals tie", ok: controls },
              {
                label: decisions.some(Boolean)
                  ? `${number(decisions.reduce((a, b) => a + b, 0))} to decide (${decisions.map((d, i) => `S${i + 1}: ${d}`).join(" · ")})`
                  : "Every difference decided",
                ok: !decisions.some(Boolean),
              },
            ]} />
          <Settings close={c} editable={editable && !busy} saving={settings.isPending} onSave={(b) => settings.mutate(b)} />
          {c.state === "approved" && (
            <div className="flex items-center gap-2 px-1 text-xs text-slate-500"><Lock size={13} /> Locked: files and decisions can no longer change.</div>
          )}
        </div>
      </div>
    </div>
  );
}
