import { ChevronDown, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Card, Checklist, cn } from "./ui";

/** Control totals: collapsed to one line when everything ties, open with failures first when not. */
export function ControlsCard({ controls, footer }: { controls: { name: string; ok: boolean }[]; footer?: ReactNode }) {
  const failed = controls.filter((c) => !c.ok);
  const [open, setOpen] = useState(failed.length > 0);
  const sorted = [...failed, ...controls.filter((c) => c.ok)];
  return (
    <Card className={cn(failed.length > 0 && "border-red-200")}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left hover:bg-slate-50"
      >
        {failed.length ? <ShieldAlert size={20} className="shrink-0 text-red-600" /> : <ShieldCheck size={20} className="shrink-0 text-emerald-600" />}
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-slate-800">
            {failed.length ? `${failed.length} of ${controls.length} control checks failed` : `All ${controls.length} control checks tie`}
          </span>
          <span className="block text-xs text-slate-500">
            {failed.length ? "The run cannot be submitted until these tie. Check the uploaded files." : "File totals, counted rows and matched amounts all agree."}
          </span>
        </span>
        <ChevronDown size={16} className={cn("shrink-0 text-slate-400 transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="border-t border-slate-100 px-4 py-3">
          <Checklist items={sorted.map((c) => ({ label: c.name, ok: c.ok }))} className="grid grid-cols-1 gap-x-6 gap-y-1.5 space-y-0 md:grid-cols-2" />
        </div>
      )}
      {footer && <div className="border-t border-slate-100 px-4 py-2 text-xs text-slate-500">{footer}</div>}
    </Card>
  );
}
