import { AlertTriangle, CheckCircle2, ChevronRight, CircleDashed, Clock3 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";

import { can, useUser } from "../auth";
import type { RunState } from "../lib/api";
import { dateTime } from "../lib/format";
import { Badge, Card, cn, StateBadge } from "./ui";

type RunLike = { id: number; state: RunState; controls_ok: boolean; created_at: string; created_by: string };
export type RunColumn<T> = { header: string; align?: "right"; cell: (run: T) => ReactNode };

const filters: { state: RunState; label: string; icon: typeof Clock3; tone: string }[] = [
  { state: "draft", label: "Drafts", icon: CircleDashed, tone: "text-slate-500" },
  { state: "submitted", label: "Awaiting approval", icon: Clock3, tone: "text-amber-600" },
  { state: "approved", label: "Approved", icon: CheckCircle2, tone: "text-emerald-600" },
];

/** Run history with state tiles that double as filters; a table on wide screens and cards on phones. */
export function RunList<T extends RunLike>({ runs, href, title, columns }: {
  runs: T[];
  href: (run: T) => string;
  /** Main label of a run, e.g. "June 2026" or "HDFC 2340 · August 2026". */
  title: (run: T) => ReactNode;
  columns: RunColumn<T>[];
}) {
  const user = useUser();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<RunState | null>(null);
  const count = (s: RunState) => runs.filter((r) => r.state === s).length;
  const shown = filter ? runs.filter((r) => r.state === filter) : runs;
  // Point each role at the runs waiting on them.
  const yourTurn: RunState | null = can(user, "checker") && count("submitted") ? "submitted" : can(user, "maker") && count("draft") ? "draft" : null;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-2 sm:gap-3">
        {filters.map(({ state, label, icon: Icon, tone }) => {
          const active = filter === state;
          return (
            <button
              key={state}
              type="button"
              onClick={() => setFilter(active ? null : state)}
              aria-pressed={active}
              className={cn(
                "rounded-xl border bg-white px-3 py-2.5 text-left shadow-sm transition-colors sm:px-4 sm:py-3",
                active ? "border-brand-600 ring-2 ring-brand-100" : "border-slate-200 hover:border-slate-300",
              )}
            >
              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <Icon size={14} className={tone} aria-hidden />
                <span className="truncate">{label}</span>
              </div>
              <div className="num mt-1 flex items-baseline gap-2">
                <span className="text-xl font-semibold">{count(state)}</span>
                {yourTurn === state && <span className="hidden text-xs font-medium text-brand-700 sm:inline">needs you</span>}
              </div>
            </button>
          );
        })}
      </div>

      {filter && (
        <div className="flex items-center gap-2 text-sm text-slate-600">
          Showing {shown.length} of {runs.length} runs
          <button onClick={() => setFilter(null)} className="text-brand-700 hover:underline">
            Show all
          </button>
        </div>
      )}

      {/* Wide screens: table */}
      <Card className="hidden overflow-x-auto md:block">
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50/80 text-left text-xs font-medium text-slate-500">
            <tr>
              <th className="px-4 py-2.5 font-medium">Run</th>
              {columns.map((c) => (
                <th key={c.header} className={cn("px-4 py-2.5 font-medium whitespace-nowrap", c.align === "right" && "text-right")}>
                  {c.header}
                </th>
              ))}
              <th className="px-4 py-2.5 font-medium">State</th>
              <th className="px-4 py-2.5 font-medium">Created</th>
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr
                key={r.id}
                onClick={() => navigate(href(r))}
                className="group cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50"
              >
                <td className="px-4 py-3">
                  <Link to={href(r)} className="font-medium text-slate-900 group-hover:text-brand-700" onClick={(e) => e.stopPropagation()}>
                    {title(r)}
                  </Link>
                  <div className="text-xs text-slate-500">Run #{r.id}</div>
                </td>
                {columns.map((c) => (
                  <td key={c.header} className={cn("num px-4 py-3 whitespace-nowrap", c.align === "right" && "text-right")}>
                    {c.cell(r)}
                  </td>
                ))}
                <td className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StateBadge state={r.state} />
                    {!r.controls_ok && (
                      <Badge tone="bad">
                        <AlertTriangle size={12} aria-hidden /> Controls failed
                      </Badge>
                    )}
                  </div>
                </td>
                <td className="px-4 py-3 text-slate-600">
                  <div className="whitespace-nowrap">{dateTime(r.created_at)}</div>
                  <div className="text-xs text-slate-500">{r.created_by}</div>
                </td>
                <td className="pr-3 text-slate-300 group-hover:text-slate-500">
                  <ChevronRight size={16} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!shown.length && <div className="p-8 text-center text-sm text-slate-500">No runs in this state.</div>}
      </Card>

      {/* Phones: cards */}
      <ul className="space-y-2 md:hidden">
        {shown.map((r) => (
          <li key={r.id}>
            <Link to={href(r)} className="block rounded-xl border border-slate-200 bg-white p-4 shadow-sm active:bg-slate-50">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="font-medium">{title(r)}</div>
                  <div className="text-xs text-slate-500">
                    Run #{r.id} · {dateTime(r.created_at)}
                  </div>
                </div>
                <StateBadge state={r.state} />
              </div>
              <dl className="num mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
                {columns.map((c) => (
                  <div key={c.header}>
                    <dt className="text-xs text-slate-500">{c.header}</dt>
                    <dd>{c.cell(r)}</dd>
                  </div>
                ))}
              </dl>
              {!r.controls_ok && (
                <div className="mt-2">
                  <Badge tone="bad">Controls failed</Badge>
                </div>
              )}
            </Link>
          </li>
        ))}
        {!shown.length && <li className="p-6 text-center text-sm text-slate-500">No runs in this state.</li>}
      </ul>
    </div>
  );
}
