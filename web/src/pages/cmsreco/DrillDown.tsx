import { Drawer } from "../../components/Drawer";
import { Badge } from "../../components/ui";
import { money, statusTone, type Line, type RecoResult, type Row } from "../../lib/cmsReco";

/** The rows behind one result line, bank/SAP on the left and CMS on the right. */
export function DrillDown({ result, row, period, onClose }: { result: RecoResult; row: Row; period: boolean; onClose: () => void }) {
  const L = result.left_label;
  const loc = String(row.Location);
  const flag = String(row["Normalized Flag"]);
  const date = String(row["Value Date"] ?? "");
  const pick = (lines: Line[]) =>
    lines.filter((l) => l.location === loc && l.dc_flag === flag && (period || l.value_date === date));
  const left = pick(result.left_lines);
  const cms = pick(result.cms_lines);
  const total = (lines: Line[]) => lines.reduce((a, l) => a + (typeof l.amount === "number" ? l.amount : 0), 0);

  const cmsCounted = (l: Line) => result.config.cms_amount_mode === "entry_amount_deduped" && l.counted === false;
  return (
    <Drawer title={`${loc} · ${flag}`} subtitle={period ? "All dates" : date}
      headerExtra={<Badge tone={statusTone(String(row.Status))}>{String(row.Status)}</Badge>} onClose={onClose}>
      <div className="grid gap-4 p-4 lg:grid-cols-2">
        <Side title={`${L} (${left.length})`} total={total(left)}
          head={result.mode === "sap" ? ["Date", "Doc", "Location source", "Amount"] : ["Date", "Ref", "Branch", "Amount"]}
          rows={left.map((l) => [period ? String(l.value_date) : "", String(l.reference_no), String(l.raw_location || "—"), money(l.amount), `${l.source_file} · row ${l.source_row}`, String(l.description ?? "")])}
          showDate={period} />
        <Side title={`CMS (${cms.length})`} total={total(cms)}
          head={["Date", "Entry", "Pickup location", "Amount"]}
          rows={cms.map((l) => [period ? String(l.value_date) : "", String(l.entry_id || "—"), String(l.raw_location || "—"), money(cmsCounted(l) ? 0 : l.amount), `${l.source_file} · row ${l.source_row}`, cmsCounted(l) ? "repeat entry_id: not counted" : ""])}
          showDate={period} />
      </div>
      <div className="px-4 pb-4 text-xs text-slate-500">Variance {money(row.Variance)} = {L} {money(row[`${L} Total`])} − CMS {money(row["CMS Total"])}</div>
    </Drawer>
  );
}

function Side({ title, total, head, rows, showDate }: { title: string; total: number; head: string[]; rows: string[][]; showDate: boolean }) {
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex items-baseline justify-between"><div className="text-sm font-semibold">{title}</div><div className="num text-sm">{money(total)}</div></div>
      <div className="max-h-[70vh] overflow-auto rounded-md border border-slate-200">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-slate-50 text-left text-slate-500">
            <tr>{head.map((h, i) => (i === 0 && !showDate ? null : <th key={h} className={`px-2 py-1.5 ${i === 3 ? "text-right" : ""}`}>{h}</th>))}</tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={4} className="px-2 py-4 text-center text-slate-500">No rows on this side</td></tr>}
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-slate-100 align-top" title={r[4]}>
                {showDate && <td className="num px-2 py-1">{r[0]}</td>}
                <td className="px-2 py-1">{r[1]}</td><td className="px-2 py-1">{r[2]}<div className="text-[11px] text-slate-400">{r[5] || r[4]}</div></td>
                <td className="num px-2 py-1 text-right">{r[3]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
