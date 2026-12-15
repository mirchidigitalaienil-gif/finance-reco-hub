import { FileSpreadsheet, FolderOpen, Upload, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";

import { Button, Card, cn } from "../../components/ui";

const OK = /\.(xlsx|xlsm|xls|csv)$/i;

/** Add several files, or a whole folder. Files stay in the browser until the run. */
export function MultiDrop({ title, hint, files, onChange }: {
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

  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-sm font-semibold text-slate-900">{title}</div>
          <div className="text-xs text-slate-500">{hint}</div>
        </div>
        <div className="flex gap-1.5">
          <Button size="sm" variant="secondary" onClick={() => filesInput.current?.click()}>
            <Upload size={14} /> Add files
          </Button>
          <Button size="sm" variant="secondary" onClick={() => folderInput.current?.click()}>
            <FolderOpen size={14} /> Add folder
          </Button>
        </div>
      </div>
      <input ref={filesInput} type="file" multiple accept=".xlsx,.xlsm,.xls,.csv" className="hidden"
        onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
      <input ref={folderInput} type="file" multiple className="hidden"
        {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
        onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={cn("mt-3 rounded-md border-2 border-dashed px-3 py-3 text-sm", drag ? "border-brand-500 bg-brand-50" : "border-slate-200")}
      >
        {files.length === 0 ? (
          <div className="py-3 text-center text-slate-500">Drop .xlsx, .xls or .csv files here</div>
        ) : (
          <ul className="space-y-1">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`} className="flex items-center gap-2">
                <FileSpreadsheet size={15} className="shrink-0 text-slate-400" aria-hidden />
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <span className="num text-xs text-slate-500">{(f.size / 1024).toFixed(0)} KB</span>
                <button type="button" aria-label={`Remove ${f.name}`} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                  onClick={() => onChange(files.filter((_, j) => j !== i))}>
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {skipped > 0 && <div className="mt-1.5 text-xs text-amber-700">{skipped} item(s) skipped: only .xlsx, .xls and .csv are used (Excel lock files are ignored).</div>}
      {files.length > 0 && (
        <div className="mt-2 text-right">
          <button type="button" className="text-xs text-slate-500 hover:text-slate-800" onClick={() => onChange([])}>Clear all</button>
        </div>
      )}
    </Card>
  );
}
