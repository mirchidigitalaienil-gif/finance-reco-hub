import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, Columns3, Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../../auth";
import { DropZone, Problems } from "../../components/DropZone";
import { LayoutMapper } from "../../components/LayoutMapper";
import { useToast } from "../../components/toast";
import { Alert, Button, Card, Checklist, Field, Input, PageHeader } from "../../components/ui";
import { api, ApiError, post, type Upload } from "../../lib/api";
import { monthName, type BankRun, type BankRunListItem } from "../../lib/bank";
import { uploadMonthLabel } from "../../lib/format";

const crumbs = [{ label: "Bank reco", to: "/bank" }, { label: "New bank reconciliation" }];

/** A 4-digit account number in the file names ("2340 JULY GL DUMP.xlsx"), ignoring years. */
function accountInNames(...names: (string | undefined)[]): string | undefined {
  const found = names.flatMap((n) => (n ?? "").match(/(?<!\d)\d{4}(?!\d)/g) ?? []).filter((d) => +d < 1990 || +d > 2100);
  return found.length && found.every((d) => d === found[0]) ? found[0] : undefined;
}

export function BankNew() {
  const user = useUser();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [sap, setSap] = useState<Upload | null>(null);
  const [bank, setBank] = useState<Upload | null>(null);
  const [account, setAccount] = useState("");
  const [opening, setOpening] = useState("");
  const runs = useQuery({ queryKey: ["bank-runs"], queryFn: () => api<BankRunListItem[]>("/api/bank/runs") });
  const accounts = useMemo(() => [...new Set((runs.data ?? []).map((r) => r.account))], [runs.data]);

  // Suggest an account: the one the file names point to, else the last one reconciled for this bank.
  const bankName = bank?.layout?.bank;
  const named = accountInNames(sap?.file_name, bank?.file_name);
  useEffect(() => {
    if (!bankName) return;
    const known = runs.data?.find((r) => (named ? r.account.includes(named) : r.bank.toUpperCase() === bankName.toUpperCase()));
    setAccount((current) => current.trim() || known?.account || (named ? `${bankName} ${named}` : `${bankName} `));
  }, [bankName, named, runs.data]);
  const accountClash = named && account.trim() && !account.includes(named);

  const run = useMutation({
    mutationFn: () =>
      post<BankRun>("/api/bank/runs", {
        sap_upload_id: sap!.id,
        bank_upload_id: bank!.id,
        account: account.trim(),
        sap_opening_rupees: opening.trim() === "" ? null : Number(opening),
      }),
    onSuccess: (r) => {
      client.invalidateQueries({ queryKey: ["bank-runs"] });
      toast(`Bank reco for ${r.account} · ${monthName(r.month)} is ready`);
      navigate(`/bank/runs/${r.id}`);
    },
  });

  if (!can(user, "maker"))
    return (
      <div className="space-y-5">
        <PageHeader title="New bank reconciliation" crumbs={crumbs} />
        <Alert level="info">Only makers start reconciliations.</Alert>
      </div>
    );

  const sameMonth = !!sap?.month && !!bank?.month && sap.month === bank.month;
  const accountOk = account.trim().length > 1;
  const openingOk = opening.trim() === "" || !isNaN(Number(opening));
  const ready = sap?.ok && bank?.ok && sameMonth && accountOk && openingOk;
  const problems = run.error instanceof ApiError ? run.error.problems : [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="New bank reconciliation"
        crumbs={crumbs}
        description="Upload the month's SAP bank GL line items and the bank statement, both exactly as exported. Last month's open items for the same account are carried forward automatically."
      />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <DropZone step={1} source="sap_gl" title="SAP bank GL line items" hint="GL dump for the bank's GL accounts (e.g. 34201511 / 512 / 901)"
          upload={sap} onUploaded={setSap} amountLabel="Net movement" showDuration={false} />
        <DropZone step={2} source="bank_statement" title="Bank statement" hint="Any bank's export for the same account and month"
          upload={bank} onUploaded={setBank} amountLabel="Net movement" showDuration={false}
          note={bank?.layout ? (
            <div className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
              <BadgeCheck size={16} className="shrink-0" /> Recognised: {bank.layout.name}
            </div>
          ) : bank?.needs_layout ? (
            <div className="flex items-start gap-2 rounded-lg bg-sky-50 px-3 py-2 text-sm text-sky-900">
              <Columns3 size={16} className="mt-0.5 shrink-0" /> A layout the Hub has not seen yet. Map its columns once below.
            </div>
          ) : null} />
      </div>
      {bank?.needs_layout && <LayoutMapper key={bank.id} upload={bank} onSaved={setBank} />}

      <Card className="grid grid-cols-1 gap-6 p-4 sm:p-5 lg:grid-cols-[1fr_1fr_auto] lg:items-start">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Bank account" hint="Open items carry forward per account.">
            <Input value={account} onChange={(e) => setAccount(e.target.value)} placeholder="e.g. HDFC 2340" list="bank-accounts" />
            <datalist id="bank-accounts">
              {accounts.map((a) => <option key={a} value={a} />)}
            </datalist>
            {accountClash && (
              <p className="mt-1.5 text-xs text-amber-700">The file names mention {named}. Check the account: open items carry forward per account.</p>
            )}
          </Field>
          <Field label="SAP opening balance (₹)" hint="Optional now; needed before submitting.">
            <Input type="number" step="0.01" inputMode="decimal" placeholder="from SAP / last BRS" value={opening} onChange={(e) => setOpening(e.target.value)} />
          </Field>
        </div>
        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Before you run</div>
          <Checklist
            items={[
              { label: "SAP GL file uploaded and readable", ok: !!sap?.ok, pending: !sap },
              bank?.needs_layout
                ? { label: "Bank statement columns mapped", ok: false, pending: true, hint: "Save the new layout below" }
                : { label: "Bank statement uploaded and readable", ok: !!bank?.ok, pending: !bank },
              {
                label: sameMonth ? `Both files are for ${uploadMonthLabel(sap!.month!)}` : "Both files are for the same month",
                ok: sameMonth,
                pending: !sap?.month || !bank?.month,
                hint: sap?.month && bank?.month && !sameMonth ? `SAP is ${uploadMonthLabel(sap.month)}, bank is ${uploadMonthLabel(bank.month)}` : undefined,
              },
              { label: "Bank account named", ok: accountOk },
              ...(openingOk ? [] : [{ label: "Opening balance must be a number", ok: false }]),
            ]}
          />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!ready} loading={run.isPending} onClick={() => run.mutate()}>
          {!run.isPending && <Play size={16} />} Run bank reconciliation
        </Button>
      </Card>
      {run.error && <Alert level="error">{run.error.message}</Alert>}
      <Problems problems={problems} />
    </div>
  );
}
