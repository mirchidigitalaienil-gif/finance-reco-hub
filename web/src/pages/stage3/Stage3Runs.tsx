import { useQuery } from "@tanstack/react-query";
import { FileStack, Plus } from "lucide-react";

import { can, useUser } from "../../auth";
import { RunList } from "../../components/RunList";
import { Alert, Card, EmptyState, LinkButton, PageHeader, PageLoader, cn } from "../../components/ui";
import { api } from "../../lib/api";
import { monthLabel, number, rupees } from "../../lib/format";
import type { Stage3RunListItem } from "../../lib/stage3";

export function Stage3Runs() {
  const user = useUser();
  const runs = useQuery({ queryKey: ["stage3-runs"], queryFn: () => api<Stage3RunListItem[]>("/api/revenue/stage3/runs") });
  const newButton = can(user, "maker") && (
    <LinkButton to="/revenue/stage3/new">
      <Plus size={16} /> New stage 3 reco
    </LinkButton>
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Revenue reco · stage 3"
        crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 3 · Manual entries" }]}
        description="Finance's manual entry trackers, merged, against SAP's manual entries (any Type except D1 / D2) on document number and profit centre; then the month's final revenue file, tied to SAP per station."
        actions={newButton}
      />
      {runs.isLoading ? (
        <PageLoader />
      ) : runs.error ? (
        <Alert level="error">{runs.error.message}</Alert>
      ) : !runs.data?.length ? (
        <Card>
          <EmptyState icon={<FileStack size={22} />} title="No stage 3 reconciliations yet" action={newButton}>
            Pick the month's stage 2 reconciliation and upload all the manual entry trackers at once to start.
          </EmptyState>
        </Card>
      ) : (
        <RunList
          runs={runs.data}
          href={(r) => `/revenue/stage3/runs/${r.id}`}
          title={(r) => monthLabel(r.month)}
          columns={[
            { header: "Trackers", align: "right", cell: (r) => number(r.totals.trackers.files) },
            { header: "Final revenue", align: "right", cell: (r) => rupees(r.final_total_paise) },
            {
              header: "Difference to SAP",
              align: "right",
              cell: (r) => {
                const diff = r.final_total_paise - r.sap_total_paise;
                return <span className={cn(Math.abs(diff) > r.tolerance_paise && "font-medium text-amber-700")}>{rupees(diff)}</span>;
              },
            },
            {
              header: "To decide",
              align: "right",
              cell: (r) => {
                const n = r.pending.items + r.pending.proposals;
                return <span className={cn(n > 0 && "font-medium text-amber-700")}>{number(n)}</span>;
              },
            },
          ]}
        />
      )}
    </div>
  );
}
