import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Drawer } from "../../components/Drawer";
import { Badge, Card, Input } from "../../components/ui";
import { api, query, type Page } from "../../lib/api";
import { lineRef, lineText, type BankLine, type BankRun } from "../../lib/bank";
import { number, rupees } from "../../lib/format";
import { levelLabel } from "../../lib/labels";
import { LineDetail } from "./BankRun";

/** One box for both sides: cheque or document number, reference, narration, party, bank name or an amount. */
export function RunSearch({ run }: { run: BankRun }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<BankLine | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 300);
    return () => clearTimeout(t);
  }, [text]);
  const hits = useQuery({
    queryKey: ["bank-search", run.id, q],
    queryFn: () => api<Page<BankLine>>(`/api/bank/runs/${run.id}/lines${query({ state: "all", q, page_size: 500 })}`),
    enabled: q.length > 1,
    placeholderData: keepPreviousData,
  });
  const items = q.length > 1 ? (hits.data?.items ?? []) : [];

  const list = (side: "sap" | "bank") => {
    const rows = items.filter((l) => l.side === side);
    return (
      <div className="min-w-0 flex-1">
        <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold">
          {side === "sap" ? "SAP" : "Bank statement"} <Badge tone="neutral">{number(rows.length)}</Badge>
        </h3>
        {rows.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 p-3 text-sm text-slate-500">No matching {side === "sap" ? "SAP" : "bank"} lines</p>
        ) : (
          <ul className="max-h-80 divide-y divide-slate-100 overflow-auto rounded-lg border border-slate-200">
            {rows.map((l) => (
              <li key={l.id}>
                <button type="button" onClick={() => setOpen(l)} className="flex w-full items-start gap-3 px-3 py-2 text-left text-sm hover:bg-slate-50">
                  <span className="w-20 shrink-0 text-slate-500">{l.date}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{lineText(l) || "—"}</span>
                    <span className="block truncate text-xs text-slate-500">{[l.doc_no, lineRef(l)].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end gap-1">
                    <span className="num">{rupees(l.amount)}</span>
                    {l.match_id ? <Badge tone="good">{levelLabel(l.level ?? "")}</Badge>
                      : l.register_id ? <Badge tone="warn">Carried from {l.carried_from}</Badge>
                      : <Badge tone="warn">Open</Badge>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  };

  return (
    <Card className="space-y-3 p-4">
      <div className="relative">
        <Search size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
        <Input type="text" value={text} onChange={(e) => setText(e.target.value)} className="pr-9 pl-9"
          placeholder="Search SAP and bank together: cheque no., document, reference, description, bank or party name, amount"
          aria-label="Search SAP and bank lines" />
        {text && (
          <button type="button" aria-label="Clear search" onClick={() => setText("")} className="absolute top-1/2 right-3 -translate-y-1/2 text-slate-400 hover:text-slate-600">
            <X size={16} />
          </button>
        )}
      </div>
      {q.length > 1 && (
        <div className="flex flex-col gap-4 lg:flex-row">
          {list("sap")}
          {list("bank")}
        </div>
      )}
      {open && (
        <Drawer title={rupees(open.amount)} subtitle={open.side === "sap" ? "SAP line" : "Bank statement line"} onClose={() => setOpen(null)}>
          <LineDetail line={open} />
        </Drawer>
      )}
    </Card>
  );
}
