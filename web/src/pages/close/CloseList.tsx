import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarCheck, Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../../auth";
import { RunList } from "../../components/RunList";
import { Alert, Badge, Button, Card, EmptyState, Field, Input, PageHeader, PageLoader, cn } from "../../components/ui";
import { api, post } from "../../lib/api";
import { STATUS_LABEL, type Close, type CloseListItem } from "../../lib/close";
import { monthLabel, number } from "../../lib/format";

const stageTone = { waiting: "neutral", built: "good", stale: "warn", failed: "bad" } as const;

/** The month after the latest one started (or this month), as "YYYY-MM" for the month picker. */
function nextMonth(closes: CloseListItem[]): string {
  const latest = closes[0]?.month;
  const d = latest ? new Date(Number(latest.slice(0, 4)), Number(latest.slice(4, 6)), 1) : new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function StartMonth({ closes }: { closes: CloseListItem[] }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [month, setMonth] = useState(nextMonth(closes));
  const start = useMutation({
    mutationFn: () => post<Close>("/api/revenue/close", { month: month.replace("-", "") }),
    onSuccess: (c) => {
      client.invalidateQueries({ queryKey: ["closes"] });
      navigate(`/revenue/close/${c.month}`);
    },
  });
  const taken = closes.some((c) => c.month === month.replace("-", ""));
  return (
    <Card className="flex flex-wrap items-end gap-3 p-4">
      <Field label="Start a month" hint="Then drop each file as it arrives: OBR and EMSIS, the SAP dump and PTOC, the trackers.">
        <Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="w-44" />
      </Field>
      <Button onClick={() => start.mutate()} disabled={!/^\d{4}-\d{2}$/.test(month) || taken} loading={start.isPending}>
        <Plus size={16} /> Start {month && /^\d{4}-\d{2}$/.test(month) ? monthLabel(month.replace("-", "")) : "month"}
      </Button>
      {taken && <span className="text-sm text-slate-500">Already started: open it below.</span>}
      {start.error && <Alert level="error" className="w-full">{start.error.message}</Alert>}
    </Card>
  );
}

export function CloseList() {
  const user = useUser();
  const closes = useQuery({ queryKey: ["closes"], queryFn: () => api<CloseListItem[]>("/api/revenue/close") });
  return (
    <div className="space-y-5">
      <PageHeader
        title="Revenue close"
        crumbs={[{ label: "Revenue reco", to: "/revenue/close" }, { label: "Revenue close" }]}
        description="One page per month: OBR vs EMSIS, EMSIS vs SAP, and the manual entries with the final revenue file. Each stage runs as soon as its files are in; the month is submitted and approved once."
      />
      {closes.isLoading ? (
        <PageLoader />
      ) : closes.error ? (
        <Alert level="error">{closes.error.message}</Alert>
      ) : (
        <>
          {can(user, "maker") && <StartMonth closes={closes.data ?? []} />}
          {!closes.data?.length ? (
            <Card>
              <EmptyState icon={<CalendarCheck size={22} />} title="No month started yet">
                Start a month above, then drop its files as they arrive.
              </EmptyState>
            </Card>
          ) : (
            <RunList
              runs={closes.data}
              href={(c) => `/revenue/close/${c.month}`}
              title={(c) => monthLabel(c.month)}
              columns={[
                ...[0, 1, 2].map((i) => ({
                  header: `Stage ${i + 1}`,
                  cell: (c: CloseListItem) => <Badge tone={stageTone[c.stages[i].status]}>{STATUS_LABEL[c.stages[i].status]}</Badge>,
                })),
                {
                  header: "To decide",
                  align: "right" as const,
                  cell: (c: CloseListItem) => <span className={cn(c.pending > 0 && "font-medium text-amber-700")}>{number(c.pending)}</span>,
                },
              ]}
            />
          )}
        </>
      )}
    </div>
  );
}
