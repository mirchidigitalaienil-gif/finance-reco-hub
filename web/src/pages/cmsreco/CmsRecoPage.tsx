import { useMutation, useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useEffect, useState } from "react";

import { Alert, Button, Card, Checklist, PageHeader, PageLoader, Tabs } from "../../components/ui";
import { ApiError } from "../../lib/api";
import { clearRules, defaultRules, fetchDefaults, loadRules, runReco, saveRules, type Mode, type RecoResult, type Rules } from "../../lib/cmsReco";
import { MultiDrop } from "./MultiDrop";
import { Results } from "./Results";
import { RulesPanel } from "./RulesPanel";

export function CmsRecoPage() {
  const defaults = useQuery({ queryKey: ["cms-reco-defaults"], queryFn: fetchDefaults, staleTime: Infinity });
  const [mode, setMode] = useState<Mode>("bank");
  const [cms, setCms] = useState<File[]>([]);
  const [other, setOther] = useState<File[]>([]);
  const [rules, setRules] = useState<Rules | null>(null);
  const [result, setResult] = useState<RecoResult | null>(null);

  useEffect(() => { if (defaults.data && !rules) setRules(loadRules(defaults.data)); }, [defaults.data, rules]);
  useEffect(() => { if (rules) saveRules(rules); }, [rules]);

  const run = useMutation({
    mutationFn: () => runReco(mode, cms, other, rules!),
    onSuccess: setResult,
  });
  const switchMode = (m: Mode) => { setMode(m); setOther([]); setResult(null); run.reset(); };

  if (defaults.isLoading || !rules || !defaults.data) return <PageLoader />;
  const leftName = mode === "bank" ? "Bank statement" : "SAP GL";
  return (
    <div className="space-y-5">
      <PageHeader title="Bank/SAP vs CMS reconciliation" crumbs={[{ label: "Home", to: "/" }, { label: "Bank/SAP vs CMS reconciliation" }]}
        description="Upload the CMS export and either the cumulative bank statement or the SAP GL dump, exactly as exported. They are compared on value date, location, debit/credit flag and amount. Files are processed in memory and nothing is saved." />
      <Card>
        <Tabs<Mode> label="Compare CMS with" value={mode} onChange={switchMode}
          tabs={[{ value: "bank", label: "CMS vs Bank statement" }, { value: "sap", label: "CMS vs SAP GL" }]} />
      </Card>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <MultiDrop step={1} title="CMS files" hint="CMS folder export: value_date, entry_amount, debit_credit_flag, pickup_location…" files={cms} onChange={setCms} />
        <MultiDrop step={2} title={`${leftName} files`}
          hint={mode === "bank" ? "Cumulative statement: Value Date, Transaction Amount, Debit / Credit, Transaction Branch…" : "SAP GL dump: Posting Date, Amount, Posting Key, G/L Acct Long Text…"}
          files={other} onChange={setOther} />
      </div>
      <Card className="grid grid-cols-1 gap-6 p-4 sm:p-5 lg:grid-cols-[1fr_auto] lg:items-start">
        <div>
          <div className="mb-2 text-sm font-medium text-slate-700">Before you run</div>
          <Checklist items={[
            { label: "CMS files added", ok: cms.length > 0, pending: !cms.length },
            { label: `${leftName} files added`, ok: other.length > 0, pending: !other.length },
          ]} />
        </div>
        <Button className="w-full lg:mt-6 lg:w-auto" disabled={!cms.length || !other.length} loading={run.isPending} onClick={() => run.mutate()}>
          {!run.isPending && <Play size={16} />} Run reconciliation
        </Button>
      </Card>
      {run.isError && <Alert level="error">{run.error instanceof ApiError ? run.error.message : "The reconciliation failed. Please try again."}</Alert>}
      <RulesPanel mode={mode} rules={rules} defaults={defaults.data} onChange={setRules}
        onReset={() => { clearRules(); setRules(defaultRules(defaults.data)); }} />
      {result && !run.isPending && <Results result={result} />}
    </div>
  );
}
