import { Download } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge, Button, Card, EmptyState, Input, Pager, Select, Stat, Tabs } from "../../components/ui";
import { downloadReport, money, statusTone, type RecoResult, type Row } from "../../lib/cmsReco";
import { DrillDown } from "./DrillDown";

const PAGE = 50;
type View = "date" | "period" | "diagnostics";

const num = (v: unknown) => (typeof v === "number" ? v : 0);

export function Results({ result }: { result: RecoResult }) {
  const L = result.left_label;
  const [view, setView] = useState<View>("date");
  const [status, setStatus] = useState("");
  const [flag, setFlag] = useState("");
  const [text, setText] = useState("");
  const [onlyOff, setOnlyOff] = useState(false);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Row | null>(null);

  const rows = view === "period" ? result.period : result.summary;
  const kpi = useMemo(() => {
    const by = (list: Row[], s: string) => list.filter((r) => r.Status === s);
    const sum = (list: Row[], k: string) => list.reduce((a, r) => a + num(r[k]), 0);
    return [
      ["Matched", "good"], ["Amount Mismatch", "bad"], [`${L} Only`, "warn"], ["CMS Only", "info"],
    ].map(([s, tone]) => ({
      status: s, tone: tone as "good" | "bad" | "warn",
      date: by(result.summary, s), period: by(result.period, s),
      variance: sum(by(result.period, s), "Variance"), dateVariance: sum(by(result.summary, s), "Variance"),
    }));
  }, [result, L]);

  const filtered = useMemo(() => {
    const t = text.trim().toUpperCase();
    return rows.filter((r) =>
      (!status || r.Status === status) && (!flag || r["Normalized Flag"] === flag) && (!onlyOff || r.Status !== "Matched") &&
      (!t || String(r.Location).includes(t) || String(r["Value Date"] ?? "").includes(t)));
  }, [rows, status, flag, text, onlyOff]);
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE));
  const shown = filtered.slice((page - 1) * PAGE, page * PAGE);
  const reset = (fn: () => void) => { fn(); setPage(1); };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {kpi.map((k) => (
          <Stat key={k.status} label={k.status} tone={k.tone === "good" ? "good" : k.tone === "bad" ? "bad" : k.tone === "warn" ? "warn" : undefined}
            value={`${(view === "period" ? k.period : k.date).length} groups`}
            sub={k.status === "Matched" ? undefined : `Variance ${money(view === "period" ? k.variance : k.dateVariance)}`}
            hint={view === "period" ? "Totals per location + flag across all dates" : "Totals per value date + location + flag"} />
        ))}
      </div>

      {result.warnings.length > 0 && (
        <Card className="border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <div className="mb-1 font-medium">Check these ({result.warnings.length})</div>
          <ul className="list-disc space-y-0.5 pl-5">{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Card>
      )}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 pr-3">
          <Tabs<View> label="Result view" value={view} onChange={(v) => reset(() => { setView(v); setStatus(""); })} tabs={[
            { value: "date", label: "By date", count: result.summary.length },
            { value: "period", label: "Whole period", count: result.period.length },
            { value: "diagnostics", label: "Diagnostics", count: result.diagnostics.length },
          ]} />
          <Button size="sm" onClick={() => downloadReport(result)}><Download size={14} /> Download Excel</Button>
        </div>

        {view === "diagnostics" ? (
          <div className="max-h-[32rem] overflow-auto p-3">
            {result.diagnostics.length === 0 ? <EmptyState title="Nothing to report" /> : (
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500"><tr><th className="py-1 pr-3">Section</th><th className="pr-3">Item</th><th>Detail</th></tr></thead>
                <tbody>{result.diagnostics.map((d, i) => (
                  <tr key={i} className="border-t border-slate-100 align-top"><td className="py-1 pr-3 text-slate-600">{d.Section}</td><td className="pr-3 font-medium">{d.Item}</td><td className="text-slate-600">{d.Detail}</td></tr>
                ))}</tbody>
              </table>
            )}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-3 py-2.5">
              <Input className="w-48" placeholder="Search location or date" value={text} onChange={(e) => reset(() => setText(e.target.value))} aria-label="Search" />
              <Select className="w-44" value={status} onChange={(e) => reset(() => setStatus(e.target.value))} aria-label="Status">
                <option value="">All statuses</option>
                {["Matched", "Amount Mismatch", `${L} Only`, "CMS Only"].map((s) => <option key={s}>{s}</option>)}
              </Select>
              <Select className="w-36" value={flag} onChange={(e) => reset(() => setFlag(e.target.value))} aria-label="Debit or credit">
                <option value="">Debit + credit</option><option>CREDIT</option><option>DEBIT</option><option>UNMAPPED</option>
              </Select>
              <label className="flex items-center gap-1.5 text-sm text-slate-600">
                <input type="checkbox" checked={onlyOff} onChange={(e) => reset(() => setOnlyOff(e.target.checked))} /> Exceptions only
              </label>
              <span className="num ml-auto text-xs text-slate-500">{filtered.length.toLocaleString("en-IN")} of {rows.length.toLocaleString("en-IN")}</span>
              <Pager page={page} pages={pages} onPage={setPage} />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs text-slate-500">
                  <tr>
                    {view === "date" && <th className="px-3 py-2">Value date</th>}
                    <th className="px-3 py-2">Location</th><th className="px-3 py-2">Flag</th>
                    <th className="px-3 py-2 text-right">{L} total</th><th className="px-3 py-2 text-right">CMS total</th>
                    <th className="px-3 py-2 text-right">Variance</th><th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2 text-right">{L} / CMS rows</th>
                    {view === "period" && <th className="px-3 py-2 text-right">Dates matched / differing</th>}
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r, i) => (
                    <tr key={i} tabIndex={0} onClick={() => setOpen(r)} onKeyDown={(e) => e.key === "Enter" && setOpen(r)}
                      className="cursor-pointer border-t border-slate-100 hover:bg-slate-50 focus:bg-slate-50 focus:outline-none">
                      {view === "date" && <td className="num px-3 py-1.5">{String(r["Value Date"])}</td>}
                      <td className="px-3 py-1.5 font-medium">{String(r.Location)}</td>
                      <td className="px-3 py-1.5">{String(r["Normalized Flag"])}</td>
                      <td className="num px-3 py-1.5 text-right">{money(r[`${L} Total`])}</td>
                      <td className="num px-3 py-1.5 text-right">{money(r["CMS Total"])}</td>
                      <td className={`num px-3 py-1.5 text-right ${num(r.Variance) ? "font-medium text-red-700" : "text-slate-400"}`}>{money(r.Variance)}</td>
                      <td className="px-3 py-1.5"><Badge tone={statusTone(String(r.Status))}>{String(r.Status)}</Badge></td>
                      <td className="num px-3 py-1.5 text-right text-slate-600">{String(r[`${L} Entry Count`])} / {String(r["CMS Entry Count"])}</td>
                      {view === "period" && <td className="num px-3 py-1.5 text-right text-slate-600">{String(r["Dates Matched"])} / {String(r["Dates With Differences"])}</td>}
                    </tr>
                  ))}
                  {shown.length === 0 && <tr><td colSpan={9}><EmptyState title="No rows match these filters" /></td></tr>}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>
      {open && <DrillDown result={result} row={open} period={view === "period"} onClose={() => setOpen(null)} />}
    </div>
  );
}
