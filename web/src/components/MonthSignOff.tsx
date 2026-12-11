import { ArrowRight, CalendarCheck } from "lucide-react";

import type { RunClose } from "../lib/close";
import { shortMonth } from "../lib/close";
import { Card, LinkButton, StateBadge } from "./ui";

/** On a stage run's page when its month has a revenue close: the run is signed off with the month, not on its own. */
export function MonthSignOff({ close }: { close: NonNullable<RunClose> }) {
  const where = `Revenue close · ${shortMonth(close.month)}`;
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center gap-2">
        <CalendarCheck size={18} className="text-brand-700" />
        <h2 className="text-sm font-semibold text-slate-900">Signed off with the month</h2>
        <StateBadge state={close.state} />
      </div>
      <p className="text-sm text-slate-600">
        {close.current
          ? `This run is part of ${where}. Decide its differences here; the month is submitted and approved once, for all three stages.`
          : `This run was replaced${close.current_run_id ? ` by run #${close.current_run_id}` : ""} in ${where} (a file changed). Its decisions were carried over to the new run.`}
      </p>
      <LinkButton to={`/revenue/close/${close.month}`} variant="secondary" className="w-full">
        Open {where} <ArrowRight size={16} />
      </LinkButton>
    </Card>
  );
}
