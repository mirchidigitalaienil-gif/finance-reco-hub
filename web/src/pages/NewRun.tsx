import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../auth";
import { DropZone, Problems } from "../components/DropZone";
import { useToast } from "../components/toast";
import { Alert, Button, Card, Checklist, Field, Input, PageHeader } from "../components/ui";
import { ApiError, post, type Run, type Upload } from "../lib/api";
import { monthLabel, uploadMonthLabel } from "../lib/format";

const crumbs = [{ label: "Revenue reco", to: "/revenue" }, { label: "New reconciliation" }];

export function NewRun() {
  const user = useUser();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [obr, setObr] = useState<Upload | null>(null);
  const [emsis, setEmsis] = useState<Upload | null>(null);
  const [tolerance, setTolerance] = useState("10");

  const run = useMutation({
    mutationFn: () =>
      post<Run>("/api/revenue/runs", {
        obr_upload_id: obr!.id,
        emsis_upload_id: emsis!.id,
        tolerance_rupees: Number(tolerance),
      }),
    onSuccess: (r) => {
      client.invalidateQueries({ queryKey: ["runs"] });
      toast(`Reconciliation for ${monthLabel(r.month)} is ready`);
      navigate(`/runs/${r.id}`);
    },
  });

  if (!can(user, "maker"))
    return (
      <div className="space-y-5">
        <PageHeader title="New reconciliation" crumbs={crumbs} />
        <Alert level="info">Only makers start reconciliations.</Alert>
      </div>
    );

  const sameMonth = !!obr?.month && !!emsis?.month && obr.month === emsis.month;
  const toleranceOk = tolerance.trim() !== "" && Number(tolerance) >= 0;
  const ready = obr?.ok && emsis?.ok && sameMonth && toleranceOk;
  const runProblems = run.error instanceof ApiError ? run.error.problems : [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="New reconciliation"
        crumbs={crumbs}
        description="Upload this month's bookings and billing reports exactly as exported. The Hub adds them up per Release Order and Agreement ID and shows every difference. Files stay on ENIL's server."
      />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <DropZone step={1} source="obr" title="Bookings report (OBR)" hint="The final OBR for the month" upload={obr} onUploaded={setObr} />
        <DropZone step={2} source="emsis" title="Billing report (EMSIS ZEMSIS119)" hint="The final ZEMSIS119 for the same month" upload={emsis} onUploaded={setEmsis} />
      </div>

      <Card className="grid grid-cols-1 gap-6 p-4 sm:p-5 lg:grid-cols-[1fr_1fr_auto] lg:items-start">
        <Field
          label="Rounding limit (₹)"
          hint={
            <>
              Differences up to this amount are marked <em>Rounding</em>; larger ones are <em>Amount difference</em> and need a review decision.
            </>
          }
        >
          <Input type="number" min={0} step="0.01" value={tolerance} onChange={(e) => setTolerance(e.target.value)} className="w-36" />
        </Field>
        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Before you run</div>
          <Checklist
            items={[
              { label: "OBR report uploaded and readable", ok: !!obr?.ok, pending: !obr },
              { label: "EMSIS report uploaded and readable", ok: !!emsis?.ok, pending: !emsis },
              {
                label: sameMonth ? `Both files are for ${uploadMonthLabel(obr!.month!)}` : "Both files are for the same month",
                ok: sameMonth,
                pending: !obr?.month || !emsis?.month,
                hint: obr?.month && emsis?.month && !sameMonth ? `OBR is ${uploadMonthLabel(obr.month)}, EMSIS is ${uploadMonthLabel(emsis.month)}` : undefined,
              },
              { label: "Rounding limit is zero or more", ok: toleranceOk },
            ]}
          />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!ready} loading={run.isPending} onClick={() => run.mutate()}>
          {!run.isPending && <Play size={16} />} Run reconciliation
        </Button>
      </Card>
      {run.error && <Alert level="error">{run.error.message}</Alert>}
      <Problems problems={runProblems} />
    </div>
  );
}
