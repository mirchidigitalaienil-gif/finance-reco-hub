import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, Columns3, Play, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../../auth";
import { DropZone, Problems } from "../../components/DropZone";
import { LayoutMapper } from "../../components/LayoutMapper";
import { useToast } from "../../components/toast";
import { Alert, Button, Card, Checklist, Field, Input, PageHeader } from "../../components/ui";
import { api, ApiError, post, type Upload } from "../../lib/api";
import { dayName, periodName, type BankRun, type BankRunListItem, type WeekMismatches } from "../../lib/bank";
import { rupees } from "../../lib/format";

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
    mutationFn: (resetFrom?: string) =>
      post<BankRun>("/api/bank/runs", {
        sap_upload_id: sap!.id,
        bank_upload_id: bank!.id,
        account: account.trim(),
        sap_opening_rupees: opening.trim() === "" ? null : Number(opening),
        weekly: true,
        reset_from: resetFrom ?? null,
      }),
    onSuccess: (r) => {
      client.invalidateQueries({ queryKey: ["bank-runs"] });
      client.invalidateQueries({ queryKey: ["bank-register"] });
      toast(`Bank reco for ${r.account} · ${periodName(r)} is ready`);
      navigate(`/bank/runs/${r.id}`);
    },
  });
  const mismatch =
    run.error instanceof ApiError && run.error.status === 409 && Array.isArray(run.error.detail?.mismatches)
      ? (run.error.detail as unknown as WeekMismatches)
      : null;

  if (!can(user, "maker"))
    return (
      <div className="space-y-5">
        <PageHeader title="New bank reconciliation" crumbs={crumbs} />
        <Alert level="info">Only makers start reconciliations.</Alert>
      </div>
    );

  const accountOk = account.trim().length > 1;
  const openingOk = opening.trim() === "" || !isNaN(Number(opening));
  const ready = sap?.ok && bank?.ok && accountOk && openingOk;
  const problems = run.error instanceof ApiError ? run.error.problems : [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="New bank reconciliation"
        crumbs={crumbs}
        description="Upload the week's SAP bank GL line items (extracted by Entry Date) and the bank statement, both exactly as exported. The run covers the day after the account's last run up to the last date in the files. Entries already reconciled in earlier weeks are left out, and earlier weeks' open items are tried again automatically."
      />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <DropZone step={1} source="sap_gl" title="SAP bank GL line items" hint="GL dump for the bank's GL accounts (e.g. 34201511 / 512 / 901)"
          upload={sap} onUploaded={setSap} amountLabel="Net movement" showDuration={false} />
        <DropZone step={2} source="bank_statement" title="Bank statement" hint="Any bank's export for the same account and week"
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
              { label: "Bank account named", ok: accountOk },
              ...(openingOk ? [] : [{ label: "Opening balance must be a number", ok: false }]),
            ]}
          />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!ready} loading={run.isPending} onClick={() => run.mutate(undefined)}>
          {!run.isPending && <Play size={16} />} Run weekly reconciliation
        </Button>
      </Card>
      {mismatch ? (
        <MismatchPanel detail={mismatch} busy={run.isPending} onReset={() => run.mutate(mismatch.reset_from)} />
      ) : (
        run.error && <Alert level="error">{run.error.message}</Alert>
      )}
      <Problems problems={problems} />
    </div>
  );
}

const KIND = { new: "Not in earlier weeks", missing: "Missing from the new file", balance: "Balance does not follow on" };

/** The new files disagree with weeks already reconciled: list why, and offer to reset from the first one. */
export function MismatchPanel({ detail, busy, onReset }: { detail: WeekMismatches; busy: boolean; onReset: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const locked = detail.runs.filter((r) => r.state !== "draft");
  return (
    <Card className="space-y-4 border-amber-300 p-4 sm:p-5">
      <div>
        <div className="font-semibold text-amber-900">The new files do not agree with the weeks already reconciled</div>
        <p className="mt-1 text-sm text-slate-600">
          {detail.count} {detail.count === 1 ? "entry differs" : "entries differ"}, the first on {dayName(detail.reset_from)}. Nothing was
          saved.
        </p>
      </div>
      <div className="max-h-72 overflow-auto rounded-lg border border-slate-200">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-slate-50 text-left text-xs text-slate-500">
            <tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Side</th><th className="px-3 py-2">What</th><th className="px-3 py-2 text-right">Amount</th></tr>
          </thead>
          <tbody>
            {detail.mismatches.map((m, i) => (
              <tr key={i} className="border-t border-slate-100 align-top">
                <td className="px-3 py-2 whitespace-nowrap">{dayName(m.date)}</td>
                <td className="px-3 py-2">{m.side === "sap" ? "SAP" : "Bank"}</td>
                <td className="px-3 py-2"><div className="text-xs font-medium text-amber-800">{KIND[m.kind]}</div>{m.text}</td>
                <td className="num px-3 py-2 text-right whitespace-nowrap">{rupees(m.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {detail.count > detail.mismatches.length && <p className="text-xs text-slate-500">Showing the first {detail.mismatches.length}.</p>}
      {locked.length ? (
        <Alert level="error">
          Run #{locked[0].id} ({locked[0].period_start ? `${dayName(locked[0].period_start)} – ` : ""}{dayName(locked[0].period_end)}) is {locked[0].state}.
          Only draft weeks can be reset: send it back first, or check the files.
        </Alert>
      ) : !confirming ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" onClick={() => setConfirming(true)}><RotateCcw size={16} /> Reset matches from {dayName(detail.reset_from)}…</Button>
          <span className="text-sm text-slate-500">Or fix the files and upload them again.</span>
        </div>
      ) : (
        <div className="space-y-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <p>
            Reset from {dayName(detail.reset_from)}? These draft weeks are taken out and their files re-run together with the new
            files in one run, so every match from that day on is worked out again:
          </p>
          <ul className="list-disc pl-5">
            {detail.runs.map((r) => (
              <li key={r.id}>Run #{r.id}: {r.period_start ? `${dayName(r.period_start)} – ` : ""}{dayName(r.period_end)}</li>
            ))}
          </ul>
          <p>Decisions on open items are kept. Match reviews in those weeks are not. The reset is in the audit log.</p>
          <div className="flex gap-2">
            <Button loading={busy} onClick={onReset}>{!busy && <RotateCcw size={16} />} Reset and run</Button>
            <Button variant="secondary" onClick={() => setConfirming(false)}>Cancel</Button>
          </div>
        </div>
      )}
    </Card>
  );
}
