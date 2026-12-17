import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { can, useUser } from "../../auth";
import { SaveBar } from "../../components/SaveBar";
import { StatementLayouts } from "../../components/StatementLayouts";
import { useToast } from "../../components/toast";
import { Alert, Badge, Button, Card, CardHeader, Field, Input, PageHeader, PageLoader, Select } from "../../components/ui";
import { api, put } from "../../lib/api";
import type { BankPattern, BankSettings, SetAsideRule } from "../../lib/bank";
import { dateTime } from "../../lib/format";

type Info = {
  active: { version: number; settings: BankSettings; note: string };
  history: { version: number; note: string; created_at: string | null }[];
};

const crumbs = [{ label: "Bank reco", to: "/bank" }, { label: "Matching settings" }];
const cleaned = (s: BankSettings): BankSettings => ({ ...s, patterns: s.patterns.map((p) => ({ ...p, contains: p.contains.filter(Boolean) })) });

export function BankSettingsPage() {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const info = useQuery({ queryKey: ["bank-settings"], queryFn: () => api<Info>("/api/bank/settings") });
  const [s, setS] = useState<BankSettings | null>(null);
  const [note, setNote] = useState("");
  useEffect(() => {
    if (info.data) setS(info.data.active.settings);
  }, [info.data]);
  const save = useMutation({
    mutationFn: () => put("/api/bank/settings", { settings: cleaned(s!), note }),
    onSuccess: () => {
      setNote("");
      toast("Matching settings saved as a new version");
      client.invalidateQueries({ queryKey: ["bank-settings"] });
    },
  });

  const header = (
    <PageHeader
      title="Bank matching settings"
      crumbs={crumbs}
      description="Windows and patterns the bank matcher uses, and how each bank's statement is read. Each change creates a new version; past runs keep what they used."
    />
  );
  if (!info.data || !s)
    return (
      <div className="space-y-5">
        {header}
        {info.error ? <Alert level="error">{info.error.message}</Alert> : <PageLoader />}
      </div>
    );
  const data = info.data;
  const editable = can(user, "admin");
  const dirty = JSON.stringify(cleaned(s)) !== JSON.stringify(data.active.settings);

  const num = (key: keyof BankSettings, label: string, hint: string, rupeesField = false) => (
    <Field label={label} hint={hint}>
      <Input
        type="number"
        min={0}
        step={rupeesField ? "0.01" : "1"}
        disabled={!editable}
        className="w-32"
        value={rupeesField ? (s[key] as number) / 100 : (s[key] as number)}
        onChange={(e) => setS({ ...s, [key]: rupeesField ? Math.round(Number(e.target.value) * 100) : Number(e.target.value) })}
      />
    </Field>
  );
  const pattern = (i: number, change: Partial<BankPattern>) => setS({ ...s, patterns: s.patterns.map((p, j) => (j === i ? { ...p, ...change } : p)) });

  return (
    <div className="space-y-5">
      {header}
      {!editable && <Alert level="info">Only admins can change these settings.</Alert>}
      <Card>
        <CardHeader title="Matching windows" description={`Version ${data.active.version}`} />
        <div className="grid grid-cols-1 gap-5 p-4 sm:grid-cols-2 lg:grid-cols-3">
          {num("tolerance_paise", "Rounding tolerance (₹)", "Reference matches may differ by this much", true)}
          {num("date_window_days", "Amount + date window (days)", "For lines with no usable reference")}
          {num("late_window_days", "Late reference window (days)", "e.g. receipts booked before the money arrives")}
          {num("reversal_window_days", "Bank refund window (days)", "Debit and its refund on the statement")}
          {num("group_window_days", "Batch payment window (days)", "Month-end salary paid up to this many days later")}
          {num("cheque_valid_days", "Cheque validity (days)", "Unpresented cheques older than this are stale (RBI: 3 months)")}
        </div>
      </Card>

      <Card>
        <CardHeader
          title="Patterns for bank lines missing in SAP"
          description="A bank line whose narration contains one of the words gets this category and proposed entry."
          action={<Badge tone="neutral">{s.patterns.length}</Badge>}
        />
        {editable ? (
          <>
            <ul className="divide-y divide-slate-100">
              {s.patterns.map((p, i) => (
                <li key={i} className="grid grid-cols-1 gap-3 p-4 md:grid-cols-2 xl:grid-cols-[1fr_1.3fr_1.3fr_1.8fr_auto] xl:items-end">
                  <Field label="Name">
                    <Input value={p.name} onChange={(e) => pattern(i, { name: e.target.value })} />
                  </Field>
                  <Field label="Narration contains">
                    <Input value={p.contains.join(", ")} placeholder="words, comma separated"
                      onChange={(e) => pattern(i, { contains: e.target.value.split(",").map((v) => v.trim()) })} />
                  </Field>
                  <Field label="Category">
                    <Input value={p.category} onChange={(e) => pattern(i, { category: e.target.value })} title={p.category} />
                  </Field>
                  <Field label="Proposed entry">
                    <Input value={p.proposed_entry} onChange={(e) => pattern(i, { proposed_entry: e.target.value })} title={p.proposed_entry} />
                  </Field>
                  <button
                    onClick={() => setS({ ...s, patterns: s.patterns.filter((_, j) => j !== i) })}
                    className="justify-self-start rounded p-2 text-slate-500 hover:bg-red-50 hover:text-red-700"
                    title="Remove pattern"
                    aria-label="Remove pattern"
                  >
                    <Trash2 size={15} />
                  </button>
                </li>
              ))}
            </ul>
            <div className="border-t border-slate-200 p-4">
              <Button variant="secondary" onClick={() => setS({ ...s, patterns: [...s.patterns, { name: "", contains: [], category: "", proposed_entry: "" }] })}>
                <Plus size={16} /> Add pattern
              </Button>
            </div>
          </>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/80 text-left text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Name</th>
                  <th className="px-4 py-2 font-medium">Narration contains</th>
                  <th className="px-4 py-2 font-medium">Category</th>
                  <th className="px-4 py-2 font-medium">Proposed entry</th>
                </tr>
              </thead>
              <tbody>
                {s.patterns.map((p, i) => (
                  <tr key={i} className="border-t border-slate-100 align-top">
                    <td className="px-4 py-2.5 font-medium">{p.name}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {p.contains.map((w) => (
                          <code key={w} className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">{w}</code>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-700">{p.category}</td>
                    <td className="px-4 py-2.5 text-slate-700">{p.proposed_entry}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <SetAsideRules rules={s.set_aside_rules ?? []} editable={editable} onChange={(rules) => setS({ ...s, set_aside_rules: rules })} />

      {editable && dirty && (
        <SaveBar
          nextVersion={data.active.version + 1}
          note={note}
          onNote={setNote}
          onDiscard={() => setS(data.active.settings)}
          onSave={() => save.mutate()}
          saving={save.isPending}
        />
      )}
      {save.error && <Alert level="error">{save.error.message}</Alert>}

      <Card>
        <CardHeader title="History" icon={<History size={16} />} />
        <ol className="divide-y divide-slate-100 text-sm">
          {data.history.map((h) => (
            <li key={h.version} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3">
              <span className="font-medium">Version {h.version}</span>
              {h.version === data.active.version && <Badge tone="good">Active</Badge>}
              <span className="text-xs text-slate-500">{dateTime(h.created_at)}</span>
              {h.note && <span className="w-full text-slate-700">“{h.note}”</span>}
            </li>
          ))}
        </ol>
      </Card>

      <StatementLayouts editable={editable} />
    </div>
  );
}

const FIELDS: { value: SetAsideRule["field"]; label: string; placeholder: string }[] = [
  { value: "date_before", label: "Dated before", placeholder: "2026-04-01" },
  { value: "category", label: "Why it is open contains", placeholder: "Stale cheque written back" },
  { value: "gl_account", label: "SAP G/L account is", placeholder: "34201510" },
  { value: "doc_type", label: "SAP document type is", placeholder: "BS" },
  { value: "amount_at_most", label: "Amount at most (₹)", placeholder: "1" },
];

/** Rules that take open lines out of the reconciliation and its BRS (e.g. cut-over entries, stale
 * write-backs). Lines set aside by hand are kept; a line brought back is never taken by a rule. */
function SetAsideRules({ rules, editable, onChange }: { rules: SetAsideRule[]; editable: boolean; onChange: (rules: SetAsideRule[]) => void }) {
  const set = (i: number, change: Partial<SetAsideRule>) => onChange(rules.map((r, j) => (j === i ? { ...r, ...change } : r)));
  return (
    <Card>
      <CardHeader
        title="Set aside automatically"
        description="Open lines matching a rule leave the reconciliation and its BRS (for example the 31 March cut-over entries or stale cheque write-backs). They are listed under Set aside and can be brought back one by one. Re-run the months to apply a changed rule."
        action={<Badge tone="neutral">{rules.filter((r) => r.enabled).length} on</Badge>}
      />
      {rules.length === 0 && <p className="px-4 pb-4 text-sm text-slate-500">No rules: nothing is set aside automatically.</p>}
      {rules.length > 0 && (
        <ul className="divide-y divide-slate-100">
          {rules.map((r, i) => {
            const field = FIELDS.find((f) => f.value === r.field) ?? FIELDS[0];
            return (
              <li key={i} className="grid grid-cols-1 gap-3 p-4 md:grid-cols-2 xl:grid-cols-[1.2fr_1fr_1.2fr_0.8fr_auto_auto] xl:items-end">
                <Field label="Name"><Input value={r.name} disabled={!editable} onChange={(e) => set(i, { name: e.target.value })} /></Field>
                <Field label="When">
                  <Select value={r.field} disabled={!editable} onChange={(e) => set(i, { field: e.target.value as SetAsideRule["field"] })}>
                    {FIELDS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                  </Select>
                </Field>
                <Field label="Value"><Input value={r.value} disabled={!editable} placeholder={field.placeholder} onChange={(e) => set(i, { value: e.target.value })} /></Field>
                <Field label="Side">
                  <Select value={r.side} disabled={!editable} onChange={(e) => set(i, { side: e.target.value as SetAsideRule["side"] })}>
                    <option value="both">SAP and bank</option>
                    <option value="sap">SAP only</option>
                    <option value="bank">Bank only</option>
                  </Select>
                </Field>
                <label className="flex items-center gap-2 pb-2 text-sm">
                  <input type="checkbox" checked={r.enabled} disabled={!editable} onChange={(e) => set(i, { enabled: e.target.checked })} /> On
                </label>
                {editable && (
                  <button onClick={() => onChange(rules.filter((_, j) => j !== i))} className="justify-self-start rounded p-2 text-slate-500 hover:bg-red-50 hover:text-red-700" title="Remove rule" aria-label="Remove rule">
                    <Trash2 size={15} />
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {editable && (
        <div className="border-t border-slate-200 p-4">
          <Button variant="secondary" onClick={() => onChange([...rules, { name: "", field: "date_before", value: "", side: "both", enabled: true }])}>
            <Plus size={16} /> Add rule
          </Button>
        </div>
      )}
    </Card>
  );
}
