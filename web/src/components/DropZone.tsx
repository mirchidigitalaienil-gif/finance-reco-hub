import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, Columns3, FileSpreadsheet, RefreshCw, TriangleAlert, Upload as UploadIcon } from "lucide-react";
import { useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from "react";

import { api, type Problem, type Upload } from "../lib/api";
import { hundredths, number, rupees, uploadMonthLabel } from "../lib/format";
import { Alert, Button, Card, Spinner, cn } from "./ui";

export function Problems({ problems }: { problems: Problem[] }) {
  if (!problems.length) return null;
  return (
    <div className="space-y-1.5">
      {problems.map((p, i) => (
        <Alert key={i} level={p.level}>
          {p.message}
        </Alert>
      ))}
    </div>
  );
}

/** Upload one export file; shows the totals to compare with the source system before running. */
export function DropZone({ step, source, title, hint, upload, onUploaded, amountLabel = "Net Amount", showDuration = true, showTotals = true, note }: {
  step: number;
  source: string;
  title: string;
  hint: string;
  upload: Upload | null;
  onUploaded: (u: Upload | null) => void;
  amountLabel?: string;
  showDuration?: boolean;
  /** False for files read only for lookups (no month or amount to check). */
  showTotals?: boolean;
  /** Shown under the file name, e.g. which bank statement layout was recognised. */
  note?: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const send = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("source", source);
      form.append("file", file);
      return api<Upload>("/api/uploads", { method: "POST", body: form });
    },
    onSuccess: onUploaded,
    onMutate: () => onUploaded(null),
  });

  const pick = (files: FileList | null) => {
    if (files?.[0]) send.mutate(files[0]);
    if (input.current) input.current.value = ""; // allow choosing the same file again after a fix
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    pick(e.dataTransfer.files);
  };
  const choose = () => input.current?.click();
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      choose();
    }
  };
  const state = send.isPending ? "busy" : upload ? (upload.needs_layout ? "todo" : upload.ok ? "ok" : "bad") : send.error ? "bad" : "empty";

  return (
    <Card className={cn(state === "ok" && "border-emerald-200", state === "bad" && "border-red-200", state === "todo" && "border-sky-200")}>
      <div className="flex items-center gap-3 border-b border-slate-200 px-4 py-3">
        <span
          className={cn(
            "flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
            state === "ok" ? "bg-emerald-100 text-emerald-700" : state === "bad" ? "bg-red-100 text-red-700" : state === "todo" ? "bg-sky-100 text-sky-700" : "bg-slate-100 text-slate-600",
          )}
        >
          {state === "ok" ? <CheckCircle2 size={16} /> : state === "bad" ? <TriangleAlert size={15} /> : state === "todo" ? <Columns3 size={15} /> : step}
        </span>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          <p className="text-xs text-slate-500">{hint}</p>
        </div>
      </div>
      <div className="space-y-3 p-4">
        <input ref={input} type="file" accept=".xlsb,.xlsx,.xls,.csv" className="hidden" onChange={(e) => pick(e.target.files)} />
        {upload ? (
          <div className="space-y-3">
            <div className="flex items-start gap-3 rounded-lg border border-slate-200 p-3">
              <FileSpreadsheet size={20} className="mt-0.5 shrink-0 text-emerald-700" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium" title={upload.file_name}>{upload.file_name}</div>
                <div className="truncate text-xs text-slate-500" title={upload.sha256}>SHA-256 {upload.sha256.slice(0, 16)}…</div>
              </div>
              <Button variant="ghost" size="sm" onClick={choose}>
                <RefreshCw size={13} /> Replace
              </Button>
            </div>
            {note}
            {!upload.needs_layout && showTotals && (
              <>
                <dl className="num grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-lg bg-slate-50 p-3 text-sm">
                  <dt className="text-slate-500">Month</dt>
                  <dd className="font-medium">{upload.month ? uploadMonthLabel(upload.month) : "—"}</dd>
                  <dt className="text-slate-500">Rows</dt>
                  <dd className="font-medium">{number(upload.rows)}</dd>
                  <dt className="text-slate-500">{amountLabel}</dt>
                  <dd className="font-medium">{rupees(upload.net_paise)}</dd>
                  {showDuration && (
                    <>
                      <dt className="text-slate-500">Duration</dt>
                      <dd className="font-medium">{hundredths(upload.duration_x100)}</dd>
                    </>
                  )}
                </dl>
                <p className="text-xs text-slate-500">Check these totals against the source system before running.</p>
              </>
            )}
            <Problems problems={upload.problems} />
          </div>
        ) : (
          <div
            role="button"
            tabIndex={0}
            aria-label={`${title}: choose a file`}
            onKeyDown={onKey}
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={onDrop}
            onClick={choose}
            className={cn(
              "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-10 text-center text-sm transition-colors",
              drag ? "border-brand-600 bg-brand-50" : "border-slate-300 hover:border-slate-400 hover:bg-slate-50",
            )}
          >
            {send.isPending ? (
              <Spinner />
            ) : (
              <span className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-500">
                <UploadIcon size={18} />
              </span>
            )}
            <span className="font-medium">{send.isPending ? "Reading file…" : drag ? "Drop to upload" : "Drop the file here, or click to choose"}</span>
            <span className="text-xs text-slate-500">.xlsb, .xlsx, .xls or .csv, exactly as exported</span>
          </div>
        )}
        {send.error && <Alert level="error">{send.error.message}</Alert>}
      </div>
    </Card>
  );
}
