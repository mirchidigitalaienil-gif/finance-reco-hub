import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookCopy, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { can, useUser } from "../../auth";
import { DropZone, Problems } from "../../components/DropZone";
import { useToast } from "../../components/toast";
import { Alert, Button, Card, CardHeader, Checklist, Field, Input, PageHeader, Select, StateBadge } from "../../components/ui";
import { ApiError, api, post, type RunListItem, type Upload } from "../../lib/api";
import { monthLabel, number, rupees } from "../../lib/format";
import type { MastersInfo, Stage2Run } from "../../lib/stage2";

const crumbs = [{ label: "Revenue reco", to: "/revenue" }, { label: "Stage 2", to: "/revenue/stage2" }, { label: "New" }];

/** "202607" -> "2026/04": SAP's fiscal year starts in April. */
export function fiscalPeriod(yyyymm: string): string {
  const year = Number(yyyymm.slice(0, 4));
  const month = Number(yyyymm.slice(4, 6));
  return `${month >= 4 ? year : year - 1}/${String(((month - 4 + 12) % 12) + 1).padStart(2, "0")}`;
}

export function Stage2New() {
  const user = useUser();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [params] = useSearchParams();
  const [stage1Id, setStage1Id] = useState<number | null>(params.get("stage1") ? Number(params.get("stage1")) : null);
  const [sap, setSap] = useState<Upload | null>(null);
  const [ptoc, setPtoc] = useState<Upload | null>(null);
  const [tolerance, setTolerance] = useState("10");

  const stage1Runs = useQuery({ queryKey: ["runs"], queryFn: () => api<RunListItem[]>("/api/revenue/runs") });
  const masters = useQuery({ queryKey: ["stage2-masters"], queryFn: () => api<MastersInfo>("/api/revenue/stage2/masters") });
  const periods = useQuery({
    queryKey: ["sap-periods", sap?.id],
    queryFn: () => api<Record<string, { lines: number; amount_paise: number }>>(`/api/revenue/stage2/sap-uploads/${sap!.id}/periods`),
    enabled: !!sap?.ok,
  });
  useEffect(() => {
    if (stage1Id === null && stage1Runs.data?.length) setStage1Id(stage1Runs.data[0].id);
  }, [stage1Id, stage1Runs.data]);

  const run = useMutation({
    mutationFn: () =>
      post<Stage2Run>("/api/revenue/stage2/runs", {
        stage1_run_id: stage1Id, sap_upload_id: sap!.id, ptoc_upload_id: ptoc!.id, tolerance_rupees: Number(tolerance),
      }),
    onSuccess: (r) => {
      client.invalidateQueries({ queryKey: ["stage2-runs"] });
      toast(`Stage 2 for ${monthLabel(r.month)} is ready`);
      navigate(`/revenue/stage2/runs/${r.id}`);
    },
  });

  if (!can(user, "maker"))
    return (
      <div className="space-y-5">
        <PageHeader title="New stage 2 reconciliation" crumbs={crumbs} />
        <Alert level="info">Only makers start reconciliations.</Alert>
      </div>
    );

  const stage1 = stage1Runs.data?.find((r) => r.id === stage1Id) ?? null;
  const period = stage1 ? fiscalPeriod(stage1.month) : null;
  const inDump = period && periods.data ? periods.data[period] : undefined;
  const counts = masters.data?.active.counts ?? {};
  const rule = masters.data?.active.masters;
  const childRule = rule
    ? [`ending ${rule.child_io_suffixes.join(" / ")}`, ...(rule.child_io_types.length ? [rule.child_io_types.join(", ")] : [])].join(" or ")
    : "…";
  const toleranceOk = tolerance.trim() !== "" && Number(tolerance) >= 0;
  const ready = !!stage1 && !!sap?.ok && !!inDump && !!ptoc?.ok && toleranceOk;
  const problems = run.error instanceof ApiError ? run.error.problems : [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="New stage 2 reconciliation"
        crumbs={crumbs}
        description="Final EMSIS against SAP: pick the month's stage 1 reconciliation (its EMSIS rows are the Final EMSIS main sheet), then upload SAP's revenue dump and this month's PTOC report exactly as exported."
      />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Card>
          <CardHeader title="1. Final EMSIS: the month's stage 1 run" description="The EMSIS rows that stage 1 counted, after the exclusion rules" />
          <div className="space-y-3 p-4">
            {stage1Runs.data && !stage1Runs.data.length ? (
              <Alert level="info">
                No stage 1 reconciliation yet. <Link to="/new" className="font-medium underline">Start one</Link> first.
              </Alert>
            ) : (
              <Field label="Stage 1 reconciliation">
                <Select value={stage1Id ?? ""} onChange={(e) => setStage1Id(Number(e.target.value))}>
                  {(stage1Runs.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {monthLabel(r.month)} · run #{r.id} · {r.state === "approved" ? "approved" : r.state === "submitted" ? "awaiting approval" : "draft"}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            {stage1 && (
              <dl className="num grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-lg bg-slate-50 p-3 text-sm">
                <dt className="text-slate-500">Month</dt>
                <dd className="font-medium">{monthLabel(stage1.month)} <span className="text-slate-500">(SAP {period})</span></dd>
                <dt className="text-slate-500">EMSIS rows counted</dt>
                <dd className="font-medium">{number(stage1.included.emsis.rows)}</dd>
                <dt className="text-slate-500">EMSIS Net Amount</dt>
                <dd className="font-medium">{rupees(stage1.included.emsis.net_paise)}</dd>
                <dt className="text-slate-500">State</dt>
                <dd><StateBadge state={stage1.state} /></dd>
              </dl>
            )}
            {stage1 && stage1.state !== "approved" && (
              <Alert level="warning">Stage 1 is not approved yet. You can run stage 2 now, but its EMSIS rows may still change.</Alert>
            )}
          </div>
        </Card>
        <DropZone step={2} source="sap_revenue" title="SAP revenue dump (Rev Dump)" hint="All 18 columns, as exported; it may hold several months"
          upload={sap} onUploaded={setSap} amountLabel="Amount, all periods" showDuration={false}
          note={periods.data && (
            <div className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="mb-1.5 text-xs font-medium text-slate-500">Periods in the file</div>
              <ul className="num space-y-0.5">
                {Object.entries(periods.data).map(([p, s]) => (
                  <li key={p} className={p === period ? "font-semibold text-slate-900" : "text-slate-600"}>
                    {p} · {number(s.lines)} lines · {rupees(s.amount_paise)} {p === period && "← this month"}
                  </li>
                ))}
              </ul>
            </div>
          )} />
        <DropZone step={3} source="ptoc" title="PTOC report (Parent IO of each child IO)" hint="This month's PTOC from SAP; it changes every month"
          upload={ptoc} onUploaded={setPtoc} showTotals={false}
          note={ptoc?.ok && (
            <p className="text-sm text-slate-600">
              {number(ptoc.rows)} child IO lines read. Child IO types ({childRule}) roll up to the Parent IO listed here; any other order is its own Parent IO.
            </p>
          )} />
      </div>

      <Card className="grid grid-cols-1 gap-6 p-4 sm:p-5 lg:grid-cols-[1fr_1fr_auto] lg:items-start">
        <div className="space-y-4">
          <Field label="Rounding limit (₹)" hint="Per item. Differences up to this amount are marked Rounding and need no decision.">
            <Input type="number" min={0} step="0.01" value={tolerance} onChange={(e) => setTolerance(e.target.value)} className="w-36" />
          </Field>
          <div className="rounded-lg bg-slate-50 p-3 text-sm">
            <div className="flex items-center gap-2 font-medium"><BookCopy size={15} className="text-slate-400" /> Masters version {masters.data?.active.version ?? "…"}</div>
            <p className="mt-1 text-xs text-slate-500">
              {number(counts.frequencies ?? 0)} stations · {number(counts.verticals ?? 0)} verticals · child IO types {childRule}.{" "}
              <Link to="/revenue/stage2/masters" className="text-brand-700 hover:underline">View or import</Link>
            </p>
          </div>
          {masters.data && !counts.frequencies && (
            <Alert level="warning">
              The masters have no stations yet. Import them from Finance's working file first, or station names will be missing from the results.
            </Alert>
          )}
        </div>
        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Before you run</div>
          <Checklist
            items={[
              { label: "Stage 1 reconciliation chosen", ok: !!stage1, pending: stage1Runs.isLoading },
              { label: "SAP dump uploaded and readable", ok: !!sap?.ok, pending: !sap },
              {
                label: period ? `The dump has lines for ${period} (${stage1 ? monthLabel(stage1.month) : ""})` : "The dump has lines for the month",
                ok: !!inDump,
                pending: !sap || periods.isLoading,
                hint: sap?.ok && periods.data && !inDump ? `It holds ${Object.keys(periods.data).join(", ")}` : undefined,
              },
              { label: "PTOC report uploaded and readable", ok: !!ptoc?.ok, pending: !ptoc },
            ]}
          />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!ready} loading={run.isPending} onClick={() => run.mutate()}>
          {!run.isPending && <Play size={16} />} Run stage 2
        </Button>
      </Card>
      {run.error && <Alert level="error">{run.error.message}</Alert>}
      <Problems problems={problems} />
    </div>
  );
}
