import { useQuery } from "@tanstack/react-query";
import { BookCopy, Plus, Scale } from "lucide-react";

import { can, useUser } from "../../auth";
import { RunList } from "../../components/RunList";
import { Alert, Card, EmptyState, LinkButton, PageHeader, PageLoader, cn } from "../../components/ui";
import { api } from "../../lib/api";
import { monthLabel, number, rupees } from "../../lib/format";
import type { Stage2RunListItem } from "../../lib/stage2";

export function Stage2Runs() {
  const user = useUser();
  const runs = useQuery({ queryKey: ["stage2-runs"], queryFn: () => api<Stage2RunListItem[]>("/api/revenue/stage2/runs") });
  const newButton = can(user, "maker") && (
    <LinkButton to="/revenue/stage2/new">
      <Plus size={16} /> New stage 2 reco
    </LinkButton>
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Revenue reco · stage 2"
        crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 2 · EMSIS vs SAP" }]}
        description="The month's Final EMSIS (from stage 1) against SAP's revenue line items, on Frequency, Vertical and Parent IO (through the month's PTOC report), both ways, plus the document check: manual SAP entries listed on their own."
        actions={
          <>
            <LinkButton to="/revenue/stage2/masters" variant="secondary">
              <BookCopy size={16} /> Stage 2 masters
            </LinkButton>
            {newButton}
          </>
        }
      />
      {runs.isLoading ? (
        <PageLoader />
      ) : runs.error ? (
        <Alert level="error">{runs.error.message}</Alert>
      ) : !runs.data?.length ? (
        <Card>
          <EmptyState icon={<Scale size={22} />} title="No stage 2 reconciliations yet" action={newButton}>
            Pick the month's stage 1 reconciliation (its Final EMSIS) and upload SAP's revenue dump to start.
          </EmptyState>
        </Card>
      ) : (
        <RunList
          runs={runs.data}
          href={(r) => `/revenue/stage2/runs/${r.id}`}
          title={(r) => monthLabel(r.month)}
          columns={[
            { header: "Billing (EMSIS)", align: "right", cell: (r) => rupees(r.totals.emsis.net_paise) },
            { header: "SAP system postings", align: "right", cell: (r) => rupees(r.totals.sap_system.revenue_paise) },
            {
              header: "Difference",
              align: "right",
              cell: (r) => (
                <span className={cn(Math.abs(r.totals.difference_paise) > r.tolerance_paise && "font-medium text-red-700")}>
                  {rupees(r.totals.difference_paise)}
                </span>
              ),
            },
            {
              header: "To decide",
              align: "right",
              cell: (r) => <span className={cn(r.pending_decisions > 0 && "font-medium text-amber-700")}>{number(r.pending_decisions)}</span>,
            },
          ]}
        />
      )}
    </div>
  );
}
