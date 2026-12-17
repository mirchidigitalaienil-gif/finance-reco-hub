import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { Alert, Card, LinkButton, PageHeader, PageLoader } from "../../components/ui";
import { fetchRun, modeLabel, shortDate } from "../../lib/cmsReco";
import { dateTime } from "../../lib/format";
import { Results } from "./Results";

/** One saved CMS reconciliation: who ran it, on which files, and its full result. */
export function CmsRunPage() {
  const user = useUser();
  const id = Number(useParams().id);
  const run = useQuery({ queryKey: ["cms-run", id], queryFn: () => fetchRun(id), staleTime: Infinity });
  const crumbs = [{ label: "Home", to: "/" }, { label: "Bank/SAP vs CMS reconciliations", to: "/bank/cms/runs" }, { label: `Run #${id}` }];

  if (run.isLoading) return <PageLoader />;
  if (run.error || !run.data)
    return (
      <div className="space-y-5">
        <PageHeader title={`CMS reconciliation #${id}`} crumbs={crumbs} />
        <Alert level="error">{run.error?.message ?? "This run could not be loaded."}</Alert>
      </div>
    );
  const r = run.data;
  const dates = r.date_from ? `${shortDate(r.date_from)}${r.date_to && r.date_to !== r.date_from ? ` – ${shortDate(r.date_to)}` : ""}` : null;
  const files = (label: string, list: typeof r.cms_files) => list && list.length > 0 && (
    <div>
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <ul className="mt-1 space-y-0.5 text-sm">{list.map((f) => <li key={f.sha256 + f.name} className="truncate" title={`SHA-256 ${f.sha256}`}>{f.name}</li>)}</ul>
    </div>
  );
  return (
    <div className="space-y-5">
      <PageHeader title={`${modeLabel(r.mode)} · run #${r.run_id}`} tabTitle={`CMS reco #${r.run_id}`} crumbs={crumbs}
        description={`Run ${dateTime(r.created_at)}${r.created_by ? ` by ${r.created_by}` : ""}${dates ? ` · value dates ${dates}` : ""}. Saved: the result below and the Excel are exactly what this run produced.`}
        actions={can(user, "maker") && <LinkButton to="/bank/cms"><Plus size={16} /> New CMS reco</LinkButton>} />
      {(r.cms_files?.length || r.other_files?.length) ? (
        <Card className="grid gap-4 p-4 sm:grid-cols-2">
          {files("CMS files", r.cms_files)}
          {files(`${r.left_label === "Bank" ? "Bank statement" : "SAP GL"} files`, r.other_files)}
        </Card>
      ) : null}
      <Results result={r} />
    </div>
  );
}
