import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, History, Lock, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { can, useUser } from "../auth";
import { SaveBar } from "../components/SaveBar";
import { useToast } from "../components/toast";
import { Alert, Badge, Button, Card, CardHeader, Input, PageHeader, PageLoader, Select, cn } from "../components/ui";
import { api, put, type RuleDef, type RulesInfo } from "../lib/api";
import { dateTime } from "../lib/format";

const cleaned = (rules: RuleDef[]) => rules.map((r) => ({ ...r, values: r.values.filter(Boolean) }));

export function Rules() {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const info = useQuery({ queryKey: ["rules"], queryFn: () => api<RulesInfo>("/api/revenue/rules") });
  const [rules, setRules] = useState<RuleDef[]>([]);
  const [note, setNote] = useState("");
  useEffect(() => {
    if (info.data) setRules(info.data.active.rules);
  }, [info.data]);

  const save = useMutation({
    mutationFn: () => put("/api/revenue/rules", { rules: cleaned(rules), note }),
    onSuccess: () => {
      setNote("");
      toast("Rules saved as a new version");
      client.invalidateQueries({ queryKey: ["rules"] });
    },
  });

  const header = (
    <PageHeader
      title="Exclusion rules"
      crumbs={[{ label: "Revenue reco", to: "/revenue" }, { label: "Exclusion rules" }]}
      description='Rows matching a rule are left out of the reconciliation on both sides and listed under "Excluded rows". Rules are checked top to bottom; the first match wins. Each change creates a new version; past runs keep the rules they used.'
    />
  );
  if (info.isLoading || !info.data)
    return (
      <div className="space-y-5">
        {header}
        {info.error ? <Alert level="error">{info.error.message}</Alert> : <PageLoader />}
      </div>
    );
  const data = info.data;
  const editable = can(user, "admin");
  const dirty = JSON.stringify(cleaned(rules)) !== JSON.stringify(data.active.rules);
  const update = (i: number, change: Partial<RuleDef>) => setRules(rules.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const move = (i: number, by: -1 | 1) => {
    const next = [...rules];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    setRules(next);
  };

  return (
    <div className="space-y-5">
      {header}
      {!editable && <Alert level="info">Only admins can change rules. Ask the Finance admin to update them.</Alert>}

      <Card>
        <CardHeader
          icon={<Lock size={16} />}
          title="Always applied"
          description="Finance's value rules, used on every new reconciliation before matching. Runs made earlier keep the logic they were made with."
        />
        <ul className="divide-y divide-slate-100 text-sm">
          {data.always_applied.map((a) => (
            <li key={a.name} className="grid gap-1 px-4 py-3 sm:grid-cols-[180px_1fr]">
              <span className="font-medium text-slate-900">{a.name}</span>
              <span className="text-slate-700">{a.text}</span>
            </li>
          ))}
          <li className="grid gap-1 px-4 py-3 sm:grid-cols-[180px_1fr]">
            <span className="font-medium text-slate-900">B-Basis (Final EMSIS)</span>
            <span className="text-slate-700">Filled from the Source Channel of each EMSIS row (the sourcing station), as in Finance's file.</span>
          </li>
        </ul>
      </Card>

      <Card>
        <CardHeader
          title="Active rules"
          description={`Version ${data.active.version}${data.active.created_at ? ` · since ${dateTime(data.active.created_at)}` : ""}`}
          action={<Badge tone="neutral">{rules.filter((r) => r.enabled).length} on</Badge>}
        />
        {editable ? (
          <>
            <div className="hidden grid-cols-[2rem_1.2fr_1fr_1fr_2fr_auto] gap-2 border-b border-slate-100 bg-slate-50/80 px-4 py-2 text-xs font-medium text-slate-500 lg:grid">
              <span>#</span>
              <span>Rule name</span>
              <span>Field</span>
              <span>Condition</span>
              <span>Values (comma separated)</span>
              <span className="w-36">On · order</span>
            </div>
            <ol className="divide-y divide-slate-100">
              {rules.map((rule, i) => (
                <li key={i} className={cn("grid grid-cols-1 gap-2 p-4 lg:grid-cols-[2rem_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1.4fr)_auto] lg:items-center", !rule.enabled && "bg-slate-50/60")}>
                  <span className="num text-xs font-medium text-slate-400">{i + 1}</span>
                  <Input aria-label="Rule name" placeholder="Rule name" value={rule.name} onChange={(e) => update(i, { name: e.target.value })} />
                  <Select aria-label="Field" value={rule.field} onChange={(e) => update(i, { field: e.target.value })}>
                    {Object.entries(data.fields).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </Select>
                  <Select aria-label="Condition" value={rule.operator} onChange={(e) => update(i, { operator: e.target.value })}>
                    {Object.entries(data.operators).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </Select>
                  <Input
                    aria-label="Values"
                    value={rule.values.join(", ")}
                    placeholder="values, comma separated"
                    onChange={(e) => update(i, { values: e.target.value.split(",").map((v) => v.trim()) })}
                  />
                  <div className="flex w-36 items-center gap-1">
                    <label className="mr-1 flex items-center gap-1.5 text-xs text-slate-700">
                      <input type="checkbox" className="accent-brand-600" checked={rule.enabled} onChange={(e) => update(i, { enabled: e.target.checked })} />
                      On
                    </label>
                    <button disabled={i === 0} onClick={() => move(i, -1)} className="rounded p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-30" title="Move up" aria-label="Move up">
                      <ArrowUp size={15} />
                    </button>
                    <button disabled={i === rules.length - 1} onClick={() => move(i, 1)} className="rounded p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-30" title="Move down" aria-label="Move down">
                      <ArrowDown size={15} />
                    </button>
                    <button onClick={() => setRules(rules.filter((_, j) => j !== i))} className="rounded p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-700" title="Remove rule" aria-label="Remove rule">
                      <Trash2 size={15} />
                    </button>
                  </div>
                </li>
              ))}
            </ol>
            <div className="border-t border-slate-200 p-4">
              <Button
                variant="secondary"
                onClick={() => setRules([...rules, { name: "", field: "deal_group", operator: "equals", values: [], enabled: true }])}
              >
                <Plus size={16} /> Add rule
              </Button>
            </div>
          </>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/80 text-left text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">#</th>
                  <th className="px-4 py-2 font-medium">Rule</th>
                  <th className="px-4 py-2 font-medium">Excludes rows where</th>
                  <th className="px-4 py-2 font-medium">State</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((rule, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    <td className="num px-4 py-2.5 text-slate-400">{i + 1}</td>
                    <td className="px-4 py-2.5 font-medium">{rule.name}</td>
                    <td className="px-4 py-2.5 text-slate-700">
                      {data.fields[rule.field] ?? rule.field} <span className="text-slate-500">{data.operators[rule.operator] ?? rule.operator}</span>{" "}
                      <span className="font-medium">{rule.values.join(", ")}</span>
                    </td>
                    <td className="px-4 py-2.5">{rule.enabled ? <Badge tone="good">On</Badge> : <Badge tone="neutral">Off</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {editable && dirty && (
        <SaveBar
          nextVersion={data.active.version + 1}
          note={note}
          onNote={setNote}
          onDiscard={() => setRules(data.active.rules)}
          onSave={() => save.mutate()}
          saving={save.isPending}
        />
      )}
      {save.error && <Alert level="error">{save.error.message}</Alert>}

      <Card>
        <CardHeader title="History" icon={<History size={16} />} />
        <ol className="divide-y divide-slate-100 text-sm">
          {data.history.map((h) => (
            <li key={h.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3">
              <span className="font-medium">Version {h.version}</span>
              {h.version === data.active.version && <Badge tone="good">Active</Badge>}
              <span className="text-xs text-slate-500">{dateTime(h.created_at)}</span>
              {h.note && <span className="w-full text-slate-700">“{h.note}”</span>}
              <span className="w-full text-xs text-slate-500">{h.rules.map((r) => r.name).join(" · ")}</span>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
