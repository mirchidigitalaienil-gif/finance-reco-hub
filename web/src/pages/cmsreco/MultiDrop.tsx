import { CheckCircle2, FileSpreadsheet, FolderOpen, Upload, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";

import { Button, Card, cn } from "../../components/ui";

const OK = /\.(xlsx|xlsm|xls|csv)$/i;

/** Step card like the bank reco upload: add several files, or a whole folder. Files stay in the browser until the run. */
export function MultiDrop({ step, title, hint, files, onChange }: {
  step: number;
  title: string;
  hint: string;
  files: File[];
  onChange: (files: File[]) => void;
}) {
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [skipped, setSkipped] = useState(0);

  function add(list: FileList | File[]) {
    const incoming = Array.from(list);
    const usable = incoming.filter((f) => OK.test(f.name) && !f.name.startsWith("~$"));
    setSkipped(incoming.length - usable.length);
    const known = new Set(files.map((f) => `${f.name}|${f.size}|${f.lastModified}`));
    onChange([...files, ...usable.filter((f) => !known.has(`${f.name}|${f.size}|${f.lastModified}`))]);
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    add(e.dataTransfer.files);
  };
  const ok = files.length > 0;

  return (
    <Card className={cn(ok && "border-emerald-200")}>
      <div className="flex items-center gap-3 border-b border-slate-200 px-4 py-3">
        <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
          ok ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600")}>
          {ok ? <CheckCircle2 size={16} /> : step}
        </span>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          <p className="text-xs text-slate-500">{hint}</p>
        </div>
      </div>
      <div className="space-y-3 p-4">
        <input ref={filesInput} type="file" multiple accept=".xlsx,.xlsm,.xls,.csv" className="hidden"
          onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
        <input ref={folderInput} type="file" multiple className="hidden"
          {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
          onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
        {ok && (
          <ul className="space-y-2">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`} className="flex items-center gap-3 rounded-lg border border-slate-200 p-3">
                <FileSpreadsheet size={20} className="shrink-0 text-emerald-700" aria-hidden />
                <span className="min-w-0 flex-1 truncate text-sm font-medium" title={f.name}>{f.name}</span>
                <span className="num text-xs text-slate-500">{(f.size / 1024).toFixed(0)} KB</span>
                <button type="button" aria-label={`Remove ${f.name}`} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                  onClick={() => onChange(files.filter((_, j) => j !== i))}>
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
        <div
          role="button"
          tabIndex={0}
          aria-label={`${title}: choose files`}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); filesInput.current?.click(); } }}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
          onClick={() => filesInput.current?.click()}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 text-center text-sm transition-colors",
            ok ? "py-5" : "py-10",
            drag ? "border-brand-600 bg-brand-50" : "border-slate-300 hover:border-slate-400 hover:bg-slate-50",
          )}
        >
          <span className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-500"><Upload size={18} /></span>
          <span className="font-medium">{drag ? "Drop to add" : ok ? "Drop more files here, or click to add" : "Drop the files here, or click to choose"}</span>
          <span className="text-xs text-slate-500">.xlsx, .xls or .csv, exactly as exported. Several files are fine.</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => folderInput.current?.click()}><FolderOpen size={14} /> Add a whole folder</Button>
          {ok && <button type="button" className="ml-auto text-xs text-slate-500 hover:text-slate-800" onClick={() => onChange([])}>Clear all</button>}
        </div>
        {skipped > 0 && <div className="text-xs text-amber-700">{skipped} item(s) skipped: only .xlsx, .xls and .csv are used (Excel lock files are ignored).</div>}
      </div>
    </Card>
  );
}
