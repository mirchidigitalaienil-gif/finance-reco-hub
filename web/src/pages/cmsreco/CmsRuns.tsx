import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Plus } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../../auth";
import { Alert, Badge, Card, EmptyState, LinkButton, PageHeader, PageLoader } from "../../components/ui";
import { fetchRuns, modeLabel, shortDate, statusTone } from "../../lib/cmsReco";
import { dateTime, number } from "../../lib/format";

const ORDER = ["Matched", "Amount Mismatch", "Bank Only", "SAP Only", "CMS Only"];

/** Every saved Bank/SAP vs CMS reconciliation, newest first. */
export function CmsRuns() {
  const user = useUser();
  const navigate = useNavigate();
  const runs = useQuery({ queryKey: ["cms-runs"], queryFn: fetchRuns });
  const newButton = can(user, "maker") && (
    <LinkButton to="/bank/cms"><Plus size={16} /> New CMS reco</LinkButton>
  );

  return (
    <div className="space-y-5">
      <PageHeader title="Bank/SAP vs CMS reconciliations" crumbs={[{ label: "Home", to: "/" }, { label: "Bank/SAP vs CMS reconciliations" }]}
        description="Every CMS comparison that has been run, newest first. Open one to see its result again or download its Excel." actions={newButton} />
      {runs.isLoading ? (
        <PageLoader />
      ) : runs.error ? (
        <Alert level="error">{runs.error.message}</Alert>
      ) : !runs.data?.length ? (
        <Card>
          <EmptyState icon={<ArrowLeftRight size={22} />} title="No CMS reconciliations yet" action={newButton}>
            Run one with the CMS export and the bank statement or SAP GL dump. Each run is saved here.
          </EmptyState>
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Run</th>
                <th className="px-4 py-2.5">Compared</th>
                <th className="px-4 py-2.5">Value dates</th>
                <th className="px-4 py-2.5">Result by date</th>
                <th className="px-4 py-2.5 text-right">Rows (other / CMS)</th>
                <th className="px-4 py-2.5">Run by</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => {
                const statuses = Object.entries(r.counts.by_status ?? {}).sort(([a], [b]) => ORDER.indexOf(a) - ORDER.indexOf(b));
                return (
                  <tr key={r.id} tabIndex={0} className="cursor-pointer border-t border-slate-100 align-top hover:bg-slate-50 focus:bg-slate-50 focus:outline-none"
                    onClick={() => navigate(`/bank/cms/runs/${r.id}`)} onKeyDown={(e) => { if (e.key === "Enter") navigate(`/bank/cms/runs/${r.id}`); }}>
                    <td className="px-4 py-3 whitespace-nowrap"><div className="font-semibold text-slate-900">#{r.id}</div><div className="text-xs text-slate-500">{dateTime(r.created_at)}</div></td>
                    <td className="px-4 py-3"><div className="font-medium">{modeLabel(r.mode)}</div>
                      <div className="text-xs text-slate-500">{r.cms_files.length} CMS · {r.other_files.length} {r.left_label === "Bank" ? "bank" : "SAP"} file{r.other_files.length === 1 ? "" : "s"}</div></td>
                    <td className="px-4 py-3 whitespace-nowrap">{shortDate(r.date_from)}{r.date_to && r.date_to !== r.date_from ? ` – ${shortDate(r.date_to)}` : ""}</td>
                    <td className="px-4 py-3"><div className="flex flex-wrap gap-1">
                      {statuses.map(([s, n]) => <Badge key={s} tone={statusTone(s)}>{s} {number(n)}</Badge>)}
                    </div></td>
                    <td className="num px-4 py-3 text-right whitespace-nowrap">{number(r.counts.left_rows)} / {number(r.counts.cms_rows)}</td>
                    <td className="px-4 py-3">{r.created_by}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
