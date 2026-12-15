import { useMutation, useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useEffect, useState } from "react";

import { Alert, Button, Card, PageHeader, PageLoader, Spinner, Tabs } from "../../components/ui";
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
      <PageHeader title="Bank vs CMS reco" crumbs={[{ label: "Bank reco" }, { label: "Bank vs CMS" }]}
        description="Compare CMS with the bank statement or the SAP GL on value date, location, debit/credit flag and amount. Files are processed in memory and nothing is saved." />
      <Card>
        <Tabs<Mode> label="Compare CMS with" value={mode} onChange={switchMode}
          tabs={[{ value: "bank", label: "CMS vs Bank statement" }, { value: "sap", label: "CMS vs SAP GL" }]} />
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <MultiDrop title="CMS files" hint="CMS folder export: value_date, entry_amount, debit_credit_flag, pickup_location…" files={cms} onChange={setCms} />
        <MultiDrop title={`${leftName} files`}
          hint={mode === "bank" ? "Cumulative statement: Value Date, Transaction Amount, Debit / Credit, Transaction Branch…" : "SAP GL dump: Posting Date, Amount in Local Currency, Posting Key, G/L Acct Long Text…"}
          files={other} onChange={setOther} />
      </div>
      <RulesPanel mode={mode} rules={rules} defaults={defaults.data} onChange={setRules}
        onReset={() => { clearRules(); setRules(defaultRules(defaults.data)); }} />
      <div className="flex items-center gap-3">
        <Button disabled={!cms.length || !other.length || run.isPending} onClick={() => run.mutate()}>
          {run.isPending ? <Spinner small /> : <Play size={16} />} Run reconciliation
        </Button>
        {run.isPending && <span className="text-sm text-slate-500">Reading files…</span>}
      </div>
      {run.isError && <Alert level="error">{run.error instanceof ApiError ? run.error.message : "The reconciliation failed. Please try again."}</Alert>}
      {result && !run.isPending && <Results result={result} />}
    </div>
  );
}
