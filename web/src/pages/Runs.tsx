import { useQuery } from "@tanstack/react-query";
import { FileBarChart2, Plus } from "lucide-react";

import { can, useUser } from "../auth";
import { RunList } from "../components/RunList";
import { Alert, Card, EmptyState, LinkButton, PageHeader, PageLoader, cn } from "../components/ui";
import { api, type RunListItem } from "../lib/api";
import { monthLabel, number, rupees } from "../lib/format";

export function Runs() {
  const user = useUser();
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api<RunListItem[]>("/api/revenue/runs") });
  const newButton = can(user, "maker") && (
    <LinkButton to="/new">
      <Plus size={16} /> New reconciliation
    </LinkButton>
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Revenue reconciliations"
        description="Bookings (OBR) compared with billing (EMSIS ZEMSIS119) for every Release Order and Agreement ID."
        actions={newButton}
      />
      {runs.isLoading ? (
        <PageLoader />
      ) : runs.error ? (
        <Alert level="error">{runs.error.message}</Alert>
      ) : !runs.data?.length ? (
        <Card>
          <EmptyState icon={<FileBarChart2 size={22} />} title="No reconciliations yet" action={newButton}>
            Upload the month's OBR and EMSIS ZEMSIS119 reports to start the first reconciliation.
          </EmptyState>
        </Card>
      ) : (
        <RunList
          runs={runs.data}
          href={(r) => `/runs/${r.id}`}
          title={(r) => monthLabel(r.month)}
          columns={[
            { header: "Bookings (OBR)", align: "right", cell: (r) => rupees(r.included.obr.net_paise) },
            {
              header: "Difference",
              align: "right",
              cell: (r) => {
                const gap = r.included.obr.net_paise - r.included.emsis.net_paise;
                return <span className={cn(Math.abs(gap) > r.tolerance_paise && "font-medium text-red-700")}>{rupees(gap)}</span>;
              },
            },
            {
              header: "Keys with a difference",
              align: "right",
              cell: (r) => {
                const n = r.statuses["Amount difference"].keys + r.statuses["Duration difference"].keys;
                return <span className={cn(n > 0 && "font-medium text-amber-700")}>{number(n)}</span>;
              },
            },
          ]}
        />
      )}
    </div>
  );
}
