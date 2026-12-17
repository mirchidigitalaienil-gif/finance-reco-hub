import { useQuery } from "@tanstack/react-query";
import { Banknote, Plus, SlidersHorizontal } from "lucide-react";

import { can, useUser } from "../../auth";
import { RunList } from "../../components/RunList";
import { Alert, Card, EmptyState, LinkButton, PageHeader, PageLoader, cn } from "../../components/ui";
import { api } from "../../lib/api";
import { monthName, type BankRunListItem } from "../../lib/bank";
import { number } from "../../lib/format";

const pct = (a: number, b: number) => `${((a / Math.max(b, 1)) * 100).toFixed(1)}%`;

export function BankRuns() {
  const user = useUser();
  const runs = useQuery({ queryKey: ["bank-runs"], queryFn: () => api<BankRunListItem[]>("/api/bank/runs") });
  const newButton = can(user, "maker") && (
    <LinkButton to="/bank/new">
      <Plus size={16} /> New bank reco
    </LinkButton>
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Bank reconciliations"
        description="SAP bank GL compared with the bank statement, producing the BRS. Lines are matched by SAP document number first, then reference, then amount and date."
        actions={
          <>
            <LinkButton to="/bank/settings" variant="secondary">
              <SlidersHorizontal size={16} /> Matching settings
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
          <EmptyState icon={<Banknote size={22} />} title="No bank reconciliations yet" action={newButton}>
            Upload the month's SAP bank GL line items and the bank statement to start. Lines still open at a month's end go to the open items register and are tried again in later months.
          </EmptyState>
        </Card>
      ) : (
        <RunList
          runs={runs.data}
          href={(r) => `/bank/runs/${r.id}`}
          title={(r) => `${r.account} · ${monthName(r.month)}`}
          columns={[
            {
              header: "SAP matched",
              align: "right",
              cell: (r) => (
                <span title={`${number(r.counts.sap_matched)} of ${number(r.counts.sap_lines)} this month`}>
                  {pct(r.counts.sap_matched, r.counts.sap_lines)}
                </span>
              ),
            },
            {
              header: "Bank matched",
              align: "right",
              cell: (r) => <span title={`${number(r.counts.bank_matched)} of ${number(r.counts.bank_lines)} this month`}>{pct(r.counts.bank_matched, r.counts.bank_lines)}</span>,
            },
            {
              header: "Open this month",
              align: "right",
              cell: (r) => {
                const n = r.counts.sap_open + r.counts.bank_open;
                const later = r.cleared_later?.lines ?? 0;
                const look = r.needs_look ?? n - later;
                return (
                  <span className="flex flex-col items-end leading-tight" title="Open at the month's end; lines a later month cleared or that have a decision need nothing more">
                    <span className={cn("font-medium", look > 0 ? "text-amber-700" : "text-emerald-700")}>
                      {look > 0 ? `${number(look)} need a look` : n ? "all settled" : "none"}
                    </span>
                    {n > 0 && (
                      <span className="text-xs font-normal text-slate-500">
                        {number(n)} open at month-end{later > 0 ? ` · ${number(later)} cleared later` : ""}
                      </span>
                    )}
                  </span>
                );
              },
            },
            {
              header: "Brought forward",
              align: "right",
              cell: (r) => {
                const n = (r.counts.bf_sap ?? 0) + (r.counts.bf_bank ?? 0);
                return <span className="text-slate-600" title="Earlier months' items still open at this month's end">{number(n)}</span>;
              },
            },
          ]}
        />
      )}
    </div>
  );
}
