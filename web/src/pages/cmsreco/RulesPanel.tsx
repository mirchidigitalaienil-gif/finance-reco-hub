import { RotateCcw } from "lucide-react";

import { Button, Field, Fold, Input, Select, Textarea } from "../../components/ui";
import type { Defaults, Mode, Rules } from "../../lib/cmsReco";

const AMOUNT_HELP: Record<string, string> = {
  entry_amount: "Sum entry_amount on every row (default)",
  entry_amount_deduped: "Count entry_amount once per entry_id (use when one entry spans several instrument rows)",
  instrument_amount: "Sum instrument_amount instead",
};

/** Mapping rules. They live in this browser only; nothing is saved on the server. */
export function RulesPanel({ mode, rules, defaults, onChange, onReset }: {
  mode: Mode;
  rules: Rules;
  defaults: Defaults;
  onChange: (r: Rules) => void;
  onReset: () => void;
}) {
  const set = <K extends keyof Rules>(key: K, value: Rules[K]) => onChange({ ...rules, [key]: value });
  const mapBox = (label: string, hint: string, key: "bankFlags" | "cmsFlags" | "sapKeys" | "aliases") => (
    <Field label={label} hint={hint}>
      <Textarea rows={5} value={rules[key]} onChange={(e) => set(key, e.target.value)} spellCheck={false} className="font-mono text-xs" />
    </Field>
  );
  return (
    <Fold title="Mapping rules" description="Flag codes, location aliases and amount handling · saved in this browser only" defaultOpen={false}
      badge={null}>
      <div className="grid gap-4 p-4 md:grid-cols-2">
        {mode === "bank"
          ? mapBox("Bank Debit / Credit labels", "One per line: LABEL=CREDIT or LABEL=DEBIT", "bankFlags")
          : mapBox("SAP Posting Key → flag", "40=CREDIT means a key-40 line is a CMS-side credit", "sapKeys")}
        {mapBox("CMS debit_credit_flag labels", "One per line: LABEL=CREDIT or LABEL=DEBIT", "cmsFlags")}
        {mapBox("Location aliases", "One per line: NAME ON ONE SIDE=NAME ON THE OTHER (e.g. CALCUTTA=KOLKATA). Cities that already match need no entry.", "aliases")}
        <div className="space-y-4">
          <Field label="CMS amount to compare" hint={AMOUNT_HELP[rules.amountMode]}>
            <Select value={rules.amountMode} onChange={(e) => set("amountMode", e.target.value)}>
              {defaults.cms_amount_modes.map((m) => <option key={m} value={m}>{m}</option>)}
            </Select>
          </Field>
          <Field label="Date order" hint="Auto reads 11/13/2026 as month-first and 13/11/2026 as day-first from the file itself.">
            <Select value={rules.dateOrder} onChange={(e) => set("dateOrder", e.target.value as Rules["dateOrder"])}>
              <option value="auto">Auto-detect</option>
              <option value="DMY">Day first (DD/MM/YYYY)</option>
              <option value="MDY">Month first (MM/DD/YYYY)</option>
            </Select>
          </Field>
          {mode === "sap" && (
            <>
              <Field label="SAP sheets to read" hint="Comma separated; blank reads every sheet. Your GL dump's CMS lines are on “CMS DATA”.">
                <Input value={rules.sapSheets} onChange={(e) => set("sapSheets", e.target.value)} placeholder="CMS DATA" />
              </Field>
              <label className="flex items-start gap-2 text-sm text-slate-700">
                <input type="checkbox" className="mt-1" checked={rules.autoAlias} onChange={(e) => set("autoAlias", e.target.checked)} />
                <span>Merge names that start with the other side's name (KANPUR UP 208 001 → KANPUR)</span>
              </label>
            </>
          )}
          <div className="text-xs text-slate-500">Amounts match within ₹{defaults.tolerance.toFixed(2)}.</div>
          <Button size="sm" variant="secondary" onClick={onReset}><RotateCcw size={14} /> Reset to defaults</Button>
        </div>
      </div>
    </Fold>
  );
}
